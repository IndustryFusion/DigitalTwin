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
"""
Which SPARQL constraints and rules of a shapes graph are compiled, and which
would be left out (openspec shacl2flink/sparql-expressions, "No SPARQL
constraint or rule is left out silently").

The two queries say what both methods and the coverage report read. left_out()
compares that with what the shapes hold and SHACL evaluates, so that a form
the queries do not match is named, also one nobody has thought of. This module
needs rdflib only: SemForge loads it with lib/query_check.py.
"""
from dataclasses import dataclass, field

from rdflib import BNode
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SH

sparql_get_all_sparql_nodes = """
SELECT ?nodeshape ?targetclass ?subjectsof ?message ?select ?severitylabel ?constraint
where {
    ?nodeshape a sh:NodeShape .
    # the instances of a class, or the attributes which carry a sub-attribute (attribute_focus)
    { ?nodeshape sh:targetClass ?targetclass . } UNION { ?nodeshape sh:targetSubjectsOf ?subjectsof . }
    ?nodeshape sh:sparql ?constraint .
    ?constraint sh:message ?message ;
            sh:select ?select .

    OPTIONAL {
        ?constraint sh:severity ?severity .
        ?severity rdfs:label ?severitylabel .
    }
    # a deactivated shape or constraint contributes nothing, as in SHACL (sh:deactivated true)
    FILTER NOT EXISTS { ?nodeshape sh:deactivated true }
    FILTER NOT EXISTS { ?constraint sh:deactivated true }
}
"""

sparql_get_all_rule_nodes = """
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX sh: <http://www.w3.org/ns/shacl#>
SELECT ?nodeshape ?targetclass ?construct ?rule
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?targetclass .
    ?nodeshape sh:rule ?rule .
    ?rule sh:construct ?construct .
    # a deactivated shape or rule contributes nothing, as in SHACL (sh:deactivated true)
    FILTER NOT EXISTS { ?nodeshape sh:deactivated true }
    FILTER NOT EXISTS { ?rule sh:deactivated true }
}

"""

TARGETS = (SH.targetClass, SH.targetSubjectsOf, SH.targetNode, SH.targetObjectsOf, SH.target)
IMPLICIT = 'implicit class target'
# The result of a shape applied with one of these is not its own: it decides about the shape that applies it.
CONNECTIVES = (SH['or'], SH.xone, SH['not'], SH.qualifiedValueShape)
# holder -> (the query, what it reads of a holder, the targets it reads)
READ = {SH.sparql: (sparql_get_all_sparql_nodes, 'constraint', SH.select, (SH.targetClass, SH.targetSubjectsOf)),
        SH.rule: (sparql_get_all_rule_nodes, 'rule', SH.construct, (SH.targetClass,))}


@dataclass
class LeftOut:
    shape: object          # the shape that holds it; for one without an IRI the nearest one with an IRI that applies it
    holder: object         # SH.sparql or SH.rule
    node: object           # the constraint or the rule
    query: str             # its sh:select or sh:construct, '' without one
    message: str
    reason: str
    # Each a set of texts. An error of the build that holds all texts of one names this already.
    named: list = field(default_factory=list)


def name(node):
    return 'a blank node' if isinstance(node, BNode) else f'<{node}>'


def term(predicate):
    return f'sh:{str(predicate)[len(str(SH)):]}'


def is_off(graph, node):
    """Deactivated: SHACL validates nothing with it."""
    return any(getattr(value, 'value', None) is True for value in graph.objects(node, SH.deactivated))


def targets(graph, shape):
    """[(the target's predicate or IMPLICIT, its value)] of a shape."""
    found = [(target, value) for target in TARGETS for value in graph.objects(shape, target)]
    if any((shape, RDF.type, kind) in graph for kind in (RDFS.Class, OWL.Class)) and \
            (SH.targetClass, shape) not in found:
        found.append((IMPLICIT, shape))
    return sorted(found, key=lambda target: (str(target[0]), str(target[1])))


def describe_target(target, value):
    if target == IMPLICIT:
        return f'{IMPLICIT} (the shape <{value}> is a class)'
    return f'target {term(target)}' + ('' if isinstance(value, BNode) else f' <{value}>')


def references(graph, shape):
    """(predicate, shape) of every shape that this one applies to its focus nodes or values."""
    for predicate in (SH.node, SH.property, SH['not'], SH.qualifiedValueShape):
        for other in graph.objects(shape, predicate):
            yield predicate, other
    for predicate in (SH['and'], SH['or'], SH.xone):
        for members in graph.objects(shape, predicate):
            for other in Collection(graph, members):
                yield predicate, other


def applied(graph):
    """{shape: None, or the (predicate, shape) it is reached from} of every shape that takes effect in SHACL: it has
    a target, or one that takes effect refers to it. Nothing deactivated."""
    subjects = {shape for holder in READ for shape in graph.subjects(holder, None)}
    subjects |= {shape for target in TARGETS for shape in graph.subjects(target, None)}
    subjects |= set(graph.subjects(RDF.type, SH.NodeShape))
    todo = [shape for shape in sorted(subjects, key=str) if targets(graph, shape) and not is_off(graph, shape)]
    found = {shape: None for shape in todo}
    while todo:
        shape = todo.pop()
        for predicate, other in references(graph, shape):
            if other not in found and not is_off(graph, other):
                found[other] = (predicate, shape)
                todo.append(other)
    return found


def compiled(graph):
    """{(shape, holder, the constraint or rule)} that the two queries read."""
    return {(row.nodeshape, holder, row[node]) for holder, (query, node, _, _) in READ.items()
            for row in graph.query(query, initNs={'sh': SH, 'rdfs': RDFS})}


def called(shape, found):
    """The shape itself, or the nearest one with an IRI that applies it: a property shape is a blank node."""
    one = shape
    while isinstance(one, BNode) and found[one] is not None:
        one = found[one][1]
    return shape if isinstance(one, BNode) else one


@dataclass(frozen=True)
class Way:
    """How a shape with a target passes nodes to another shape."""
    first: object            # the shape with the target
    classes: frozenset       # the nodes are of all of these classes; empty: not known
    steps: tuple             # the predicates, from `first` to the shape

    @property
    def connective(self):
        return next((step for step in self.steps if step in CONNECTIVES), None)


def ways(graph):
    """{shape: [Way]}: every way on which a shape that takes effect is applied. Two that differ in neither the first
    shape, nor the classes, nor whether a connective decides are one, so shapes that apply each other come to an end."""
    todo = []
    for shape, reached in applied(graph).items():
        if reached is None:
            todo += [(shape, Way(shape, frozenset([value] if target == SH.targetClass else []), ()))
                     for target, value in targets(graph, shape)]
    found, seen = {}, set()
    while todo:
        shape, way = todo.pop(0)
        for predicate, other in sorted(references(graph, shape), key=lambda one: (str(one[0]), str(one[1]))):
            if is_off(graph, other):
                continue
            # a property shape goes on with the values, of which its sh:class says something
            classes = frozenset(graph.objects(other, SH['class'])) if (other, SH.path, None) in graph else way.classes
            on = Way(way.first, classes, way.steps + (predicate,))
            state = (other, on.first, classes, on.connective is not None)
            if state not in seen:
                seen.add(state)
                found.setdefault(other, []).append(on)
                todo.append((other, on))
    return found


def not_covered(graph, shape, passed, classes_of):
    """The reason to name a constraint compiled for the target classes of `shape` only, '' when every node that other
    shapes pass to it is one of them. `classes_of(cls)`: the class and its superclasses."""
    own = set(graph.objects(shape, SH.targetClass))
    said, missing, decides = [], set(), False
    for way in passed:
        if way.connective is None and any(own & classes_of(cls) for cls in way.classes):
            continue
        decides = decides or way.connective is not None
        missing |= way.classes if way.connective is None else set()
        nodes = ' and '.join(f'<{cls}>' for cls in sorted(way.classes))
        text = f'{name(way.first)} applies it with {", ".join(term(step) for step in way.steps)} to ' + \
            (f'nodes of the class {nodes}' if nodes else 'nodes whose class is not known')
        said.append(text + (f', and {term(way.connective)} needs its result' if way.connective is not None else ''))
    if not said:
        return ''
    reason = 'It is compiled for the target of its shape only. SHACL evaluates it for other nodes too: ' + \
        '; '.join(sorted(set(said))) + '.'
    if own and not decides:
        which = ' and '.join(f'<{cls}>' for cls in sorted(missing)) or 'the class of these nodes'
        reason += f' A further sh:targetClass of the shape, {which}, has it checked for them.'
    return reason


def why(graph, shape, holder, node, reached):
    """(reasons, named) of a constraint or rule that is not compiled."""
    text = READ[holder][2]
    path = graph.value(shape, SH.path)
    if path is not None:
        where = '' if isinstance(path, BNode) else f' (sh:path <{path}>)'
        named = [(f'the property shape for <{path}> in node shape <{reached[1]}> produced no constraint',)] \
            if reached else []
        return [f'It is held by a property shape{where}. Only one that a node shape holds itself is compiled.'], named
    reasons = []
    if (shape, RDF.type, SH.NodeShape) not in graph:
        reasons.append('The shape does not have the type sh:NodeShape.')
    if not targets(graph, shape) and reached is not None:
        predicate, other = reached
        reasons.append(f'The shape has no target, and {name(other)} applies it with {term(predicate)}. Only one of '
                       'a shape with a target of its own is compiled.')
    if (node, text, None) not in graph:
        reasons.append(f'It has no {term(text)}' + (': only a rule with one (sh:SPARQLRule) is compiled.'
                                                    if holder == SH.rule else '.'))
    if holder == SH.sparql and (node, SH.message, None) not in graph:
        reasons.append('It has no sh:message of its own, which the alert needs.')
    return reasons, [(f'<{shape}> holds an sh:sparql constraint',)] if holder == SH.sparql else []


def left_out(graph, knowledge=()):
    """[LeftOut]: every SPARQL constraint and rule that SHACL evaluates and that is compiled not at all, or not for
    every target of its shape, or not for every node that another shape passes to its shape. `graph` holds the shapes
    as they are written, `knowledge` the triples a build adds to them: the subclasses of both count."""
    read = compiled(graph)
    effective = applied(graph)
    passed = ways(graph)

    def classes_of(cls):
        found, todo = set(), [cls]
        while todo:
            one = todo.pop()
            if one not in found:
                found.add(one)
                todo += graph.objects(one, RDFS.subClassOf)
                todo += knowledge.objects(one, RDFS.subClassOf) if knowledge else []
        return found

    found = []
    for shape, reached in effective.items():
        own = targets(graph, shape)
        for holder, (_, _, text, readable) in READ.items():
            if holder == SH.rule and not own:
                continue                # a rule is for the targets of its own shape
            for node in graph.objects(shape, holder):
                if is_off(graph, node):
                    continue
                reasons, named = [], []
                if (shape, holder, node) not in read:
                    reasons, named = why(graph, shape, holder, node, reached)
                other = [target for target in own if target[0] not in readable]
                if other:
                    only = ' and '.join(term(target) for target in readable)
                    reasons.append(f'It is not compiled for the {", the ".join(describe_target(*t) for t in other)}; '
                                   f'the build supports {only} for it.')
                    # what the build refuses a shape with sh:targetSubjectsOf for
                    named = named + [(f'<{shape}>', 'the target sh:targetSubjectsOf and')]
                if holder == SH.sparql and (shape, holder, node) in read:
                    reasons += filter(None, [not_covered(graph, shape, passed.get(shape, ()), classes_of)])
                if not reasons and (shape, holder, node) in read:
                    continue
                found.append(LeftOut(called(shape, effective), holder, node, str(graph.value(node, text) or ''),
                                     str(graph.value(node, SH.message) or ''),
                                     ' '.join(reasons) or 'Its form is not supported.', named))
    return sorted(found, key=lambda one: (str(one.shape), str(one.holder), one.message, one.query))


def is_named(one, said):
    """One of the texts names it already."""
    return any(all(part in text for part in parts) for parts in one.named for text in said)
