#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""The applicable-set enumerator (implementation-plan.md H1).

A SHACL engine reports violations and nothing else. Conformance is the ABSENCE
of a result -- which is exactly the silence invariant V1 forbids us to read as
success, because it is also what a constraint that never ran produces.

So the set of constraints that SHOULD have been evaluated is computed
independently of the validator, and the engine's results are subtracted from it:

    in the report            -> VIOLATED
    enumerated, not reported -> CONFORMANT
    shape with no target     -> NOT_APPLICABLE
    enumerated badly, or engine error -> NOT_EVALUATED

The enumerator is a second, partial implementation of SHACL targeting, and it
can drift from pyshacl's. That is caught rather than assumed: every reported
result must map onto an enumerated pair, and one that does not is an enumerator
bug reported as such. Drift in the other direction -- enumerating something
pyshacl does not check -- shows up as a constraint that is CONFORMANT on every
example forever, which is what the coverage report exists to surface.
"""

from rdflib import BNode, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH

from . import prefixes
from .normalise import UNIT_CODE, UNIT_SUFFIX, inverse_predicate, layered, local, owner_and_edge

from ..ngsild.kinds import PAYLOAD_PATHS  # noqa: E402

NGSILD_VALUE_PATHS = set(PAYLOAD_PATHS)

# SHACL parameter -> the constraint component pyshacl names in its report.
# Only parameters that actually produce a result belong here: sh:path and
# sh:order describe a shape, they do not constrain anything.
PARAMETERS = {
    SH.minCount: 'MinCountConstraintComponent',
    SH.maxCount: 'MaxCountConstraintComponent',
    SH.datatype: 'DatatypeConstraintComponent',
    SH.nodeKind: 'NodeKindConstraintComponent',
    SH['class']: 'ClassConstraintComponent',
    SH.minInclusive: 'MinInclusiveConstraintComponent',
    SH.maxInclusive: 'MaxInclusiveConstraintComponent',
    SH.minExclusive: 'MinExclusiveConstraintComponent',
    SH.maxExclusive: 'MaxExclusiveConstraintComponent',
    SH.minLength: 'MinLengthConstraintComponent',
    SH.maxLength: 'MaxLengthConstraintComponent',
    SH.pattern: 'PatternConstraintComponent',
    SH.hasValue: 'HasValueConstraintComponent',
    SH['in']: 'InConstraintComponent',
    SH.node: 'NodeConstraintComponent',
    SH['or']: 'OrConstraintComponent',
    SH['and']: 'AndConstraintComponent',
    SH.xone: 'XoneConstraintComponent',
    SH['not']: 'NotConstraintComponent',
}


def subclasses_of(graph, cls):
    """cls and everything below it through rdfs:subClassOf*.

    sh:targetClass goes through the subclass closure -- that is SHACL, and it is
    why a Plasmacutter is a target of a shape written for Cutter.
    """
    found = {cls}
    pending = [cls]
    while pending:
        current = pending.pop()
        for sub in graph.subjects(RDFS.subClassOf, current):
            if sub not in found:
                found.add(sub)
                pending.append(sub)
    return found


def focus_nodes(shape, shapes_graph, data_graph, knowledge_graph=None):
    """Every node a shape targets, by any of SHACL's target mechanisms."""
    typing = data_graph
    closure = knowledge_graph if knowledge_graph is not None else shapes_graph

    nodes = set()
    for cls in shapes_graph.objects(shape, SH.targetClass):
        for member in subclasses_of(closure, cls):
            nodes.update(typing.subjects(RDF.type, member))
    for node in shapes_graph.objects(shape, SH.targetNode):
        nodes.add(node)
    for predicate in shapes_graph.objects(shape, SH.targetSubjectsOf):
        nodes.update(typing.subjects(predicate, None))
    for predicate in shapes_graph.objects(shape, SH.targetObjectsOf):
        nodes.update(typing.objects(None, predicate))
    # Implicit class target: a shape that is itself a class targets its instances.
    if (shape, RDF.type, RDFS.Class) in shapes_graph or \
            (shape, RDF.type, OWL.Class) in shapes_graph:
        for member in subclasses_of(closure, shape):
            nodes.update(typing.subjects(RDF.type, member))
    # A SPARQL target (SHACL-AF): whatever its SELECT binds to ?this.
    for target in shapes_graph.objects(shape, SH.target):
        for select in shapes_graph.objects(target, SH.select):
            nodes.update(_sparql_target(shapes_graph, target, str(select), typing))
        # An instance of a SPARQL target type: the type's SELECT, with the
        # instance's parameter values pre-bound by the local names of their paths.
        for kind in shapes_graph.objects(target, RDF.type):
            for select in shapes_graph.objects(kind, SH.select):
                bindings = {}
                for parameter in shapes_graph.objects(kind, SH.parameter):
                    path = shapes_graph.value(parameter, SH.path)
                    value = shapes_graph.value(target, path) if isinstance(path, URIRef) else None
                    if value is not None:
                        bindings[local(path)] = value
                nodes.update(_sparql_target(shapes_graph, kind, str(select), typing, bindings))
    return nodes


def _sparql_target(shapes_graph, target, select, data_graph, bindings=None):
    """?this of a SPARQL target's SELECT, with its sh:prefixes declared."""
    from rdflib import Variable

    try:
        rows = data_graph.query('\n'.join(prefixes.lines(shapes_graph, target) + [select]),
                                initBindings={Variable(k): v for k, v in (bindings or {}).items()})
    except Exception:                               # noqa: BLE001
        return set()                                # pyshacl will say why
    return {row.this for row in rows if getattr(row, 'this', None) is not None}


def _constraints_of(node, shapes_graph):
    """The constraint components a single shape node declares: SHACL's own,
    and those the shapes graph defines (custom_components)."""
    found = {name for parameter, name in PARAMETERS.items()
             if (node, parameter, None) in shapes_graph}
    if not _components(shapes_graph):
        return sorted(found)
    kind = 'property' if (node, SH.path, None) in shapes_graph else 'node'
    for name, required, optional, kinds in _components(shapes_graph):
        used = [p for p in required | optional if (node, p, None) in shapes_graph]
        if kind in kinds and used and all((node, p, None) in shapes_graph for p in required):
            found.add(name)
    return sorted(found)


def custom_components(shapes_graph):
    """[(name, mandatory parameters, optional parameters, shape kinds)] of every
    constraint component the shapes graph defines (SHACL 6): a shape uses one
    by carrying a value for each of its mandatory parameters. Its validators
    say for which shapes: sh:validator for both kinds, sh:nodeValidator for
    node shapes, sh:propertyValidator for property shapes. Named as pyshacl
    names it in a result."""
    from ..rdfio.frozen import derived

    return derived(shapes_graph, 'custom_components', lambda: _custom_components(shapes_graph))


_components = custom_components


def _custom_components(shapes_graph):
    from rdflib import Literal

    from .shapes import component_classes, globals_of

    classes = component_classes(shapes_graph)
    found = []
    for component in sorted(globals_of(shapes_graph), key=str):
        if not any((component, RDF.type, cls) in shapes_graph for cls in classes):
            continue
        required, optional = set(), set()
        for parameter in shapes_graph.objects(component, SH.parameter):
            path = shapes_graph.value(parameter, SH.path)
            if not isinstance(path, URIRef):
                continue
            flag = shapes_graph.value(parameter, SH.optional)
            (optional if isinstance(flag, Literal) and flag.toPython() is True else required).add(path)
        kinds = set()
        if (component, SH.validator, None) in shapes_graph:
            kinds |= {'node', 'property'}
        if (component, SH.nodeValidator, None) in shapes_graph:
            kinds.add('node')
        if (component, SH.propertyValidator, None) in shapes_graph:
            kinds.add('property')
        if required | optional and kinds:
            found.append((local(component), frozenset(required), frozenset(optional),
                          frozenset(kinds)))
    return found


def _walk(node, shapes_graph, attribute, seen, value_path=None):
    """(attribute, component) pairs under a shape node, recursively.

    `attribute` is the NGSI-LD attribute a constraint is attributed to. A nested
    shape on ngsild:hasValue constrains the value of the attribute above it, so
    it keeps that attribute's name -- matching how a result is named on the way
    back out (normalise.attribute_name).
    """
    if node in seen:
        return []
    seen.add(node)

    pairs = [(layered(attribute, value_path, component), component)
             for component in _constraints_of(node, shapes_graph)]

    for child in shapes_graph.objects(node, SH.property):
        path = shapes_graph.value(child, SH.path)
        if isinstance(path, URIRef) and str(path) == UNIT_CODE:
            child_attribute = attribute + UNIT_SUFFIX
        elif isinstance(path, URIRef) and str(path) not in NGSILD_VALUE_PATHS:
            child_attribute = local(path)
        else:
            # An NGSI-LD inverse path is a two-hop sequence reported as an
            # unnamed blank node; it must resolve to the SAME name the adapter
            # gives it on the way back out, or a violation of it would look
            # like enumerator drift. Nothing in the corpus violates the
            # cartridge exclusivity rule, so this disagreement could not
            # surface there -- test_inverse_path_constraint_does_not_look_like_drift
            # makes one violate it.
            predicate = inverse_predicate(path, shapes_graph) \
                if isinstance(path, BNode) else None
            child_attribute = local(predicate) if predicate is not None else attribute
        on_value = path if isinstance(path, URIRef) and str(path) in NGSILD_VALUE_PATHS else None
        pairs.extend(_walk(child, shapes_graph, child_attribute, seen, on_value))
    return pairs


def constraints_of_shape(shape, shapes_graph):
    """Every (attribute, component) a node shape declares.

    SPARQL constraints and rules are node-level: they are attributed to the
    shape, not to an attribute, because their bodies may touch many.
    """
    return _declared(shape, shapes_graph, '')


def _declared(shape, shapes_graph, attribute):
    """constraints_of_shape, every name rooted at `attribute`: '' for an entity, and for an attribute that
    is a focus node (sh:targetSubjectsOf) its name, as the adapter climbs to it (normalise.attribute_name)."""
    pairs = _walk(shape, shapes_graph, attribute, set())
    if (shape, SH.sparql, None) in shapes_graph or \
            ((shape, SH.targetSubjectsOf, None) in shapes_graph and _nested_sparql(shape, shapes_graph)):
        # A SPARQL constraint of a shape whose focus may be an attribute is the node shape's, wherever in
        # it it is declared (normalise.targets_subjects)
        pairs.append(('', 'SPARQLConstraintComponent'))
    return sorted(set(pairs))


def _nested_sparql(shape, shapes_graph):
    """Whether a property shape under the shape, at any depth, has an sh:sparql."""
    seen = set()
    pending = list(shapes_graph.objects(shape, SH.property))
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        if (node, SH.sparql, None) in shapes_graph:
            return True
        pending.extend(shapes_graph.objects(node, SH.property))
    return False


def enumerate_pairs(shapes_graph, data_graph, knowledge_graph=None, shapes=None):
    """{(resource, attribute, component, shape)} that should be evaluated.

    Returns (pairs, inapplicable) where inapplicable holds the shapes whose
    target matched nothing -- reported NOT_APPLICABLE rather than omitted, so a
    shape that silently stopped matching anything is visible.
    """
    from .shapes import targeted_shapes

    pairs = set()
    inapplicable = []
    for shape in (shapes if shapes is not None else targeted_shapes(shapes_graph)):
        declared = constraints_of_shape(shape, shapes_graph)
        if not declared:
            continue
        targets = focus_nodes(shape, shapes_graph, data_graph, knowledge_graph)
        if not targets:
            inapplicable.append((str(shape), declared))
            continue
        subjects_of = (shape, SH.targetSubjectsOf, None) in shapes_graph
        for node in targets:
            resource, constraints = node, declared
            if subjects_of and isinstance(node, BNode):
                # An attribute as the focus node: every constraint is its entity's, named as the adapter names
                # it on the way out (normalise.attribute_name), and a SPARQL constraint is the node shape's, as
                # the platform alerts (normalise.targets_subjects)
                resource, edge = owner_and_edge(node, data_graph)
                if resource is None:
                    continue
                constraints = _declared(shape, shapes_graph, local(edge) if edge is not None else '')
            for attribute, component in constraints:
                pairs.add((str(resource), attribute, component, str(shape)))
    return pairs, inapplicable
