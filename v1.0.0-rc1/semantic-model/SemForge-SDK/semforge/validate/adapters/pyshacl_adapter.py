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

"""The pyshacl adapter.

Two things here are not obvious and both were learned the expensive way in
shacl2flink/tests/pyshacl-compare/compare.py:

* The knowledge graph belongs in the DATA graph, not in ont_graph. Passed as
  ont_graph it is invisible to sh:class, so every sh:class over a value typed
  only by the knowledge -- `iff:state_OFF a iff:MachineState` -- reports a
  violation that is not one. The validator has to see the same world the
  constraints are written against.

* advanced=True. SHACL-AF is what sh:rule and sh:sparql need, and the kms
  shapes are mostly those.
"""

import pyshacl
from rdflib import Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH

from .. import normalise
from ..applicable import focus_nodes
from ..results import UNTYPED, Cause, Result, Status


def _private_copy(shapes_graph):
    """pyshacl's own copy of a shapes graph, made once per graph.

    What pyshacl writes into it are the same axioms on every run, so a copy it
    has written into before validates exactly as a fresh one -- and copying the
    21,276 triples of the OPC UA pump shapes cost 0.6 s per validation. The
    graph given here is never edited (validate/shapes.subgraph_for keeps one
    per shape set, frozen). Kept only with a frozen graph (rdfio/frozen.py):
    any other is copied every time.
    """
    from ...rdfio.frozen import derived

    def copy():
        shapes = Graph()
        for prefix, namespace in shapes_graph.namespaces():
            shapes.bind(prefix, namespace)
        for triple in shapes_graph:
            shapes.add(triple)
        return shapes
    return derived(shapes_graph, 'pyshacl_copy', copy)


def run(data_graph, shapes_graph, knowledge_graph=None, view='current'):
    """Validate and return normalised Results (violations only).

    A SHACL engine reports violations and nothing else, so every Result here is
    VIOLATED. Establishing which constraints were evaluated and CONFORMED is the
    applicable-set enumerator's job (H1, M2) -- deliberately not faked here,
    because a conformant status this function cannot justify would be exactly
    the silence invariant V1 forbids.
    """
    data = Graph()
    for triple in data_graph:
        data.add(triple)
    if knowledge_graph is not None:
        for triple in knowledge_graph:
            data.add(triple)

    # pyshacl MUTATES the shapes graph it is given -- it injects RDFS axioms
    # such as `owl:Class rdfs:subClassOf rdfs:Class` into it. Handing it the
    # package's own graph makes that graph drift: a cached package accumulates
    # them, and a semantic diff between a validated and an unvalidated copy of
    # the same file reports changes that are not in either file.
    shapes = _private_copy(shapes_graph)

    # `data` is this call's own copy: pyshacl need not clone it again.
    _, report, _ = pyshacl.validate(
        data, shacl_graph=shapes,
        advanced=True, inplace=True, do_owl_imports=False)
    if not isinstance(report, Graph):
        # pyshacl refused the shapes (a ValidationFailure, for instance a
        # SPARQL constraint with SERVICE, MINUS or VALUES) instead of
        # validating: say so rather than read a report that is not one.
        from ...errors import PackageError
        raise PackageError(f'the shapes cannot be validated: {report}')

    results = []
    # The focus nodes of a shape that names a shared part, once per validation.
    focus = {}

    def focus_of(shape):
        if shape not in focus:
            focus[shape] = focus_nodes(shape, shapes, data)
        return focus[shape]

    # A part shared by several shapes is validated once through each, and
    # pyshacl reports each of those under the part: each goes to every shape
    # that targets the entity, once (normalise.owners).
    climbed = set()
    # (row, messages) of each (entity, SPARQL constraint) of a shape with sh:targetSubjectsOf.
    merged = {}
    for node in report.objects(None, SH.result):
        focus_node = report.value(node, SH.focusNode)
        path = report.value(node, SH.resultPath)
        component = normalise.local(report.value(node, SH.sourceConstraintComponent))
        source = report.value(node, SH.sourceShape)
        severity = normalise.local(report.value(node, SH.resultSeverity) or SH.Violation)
        message = report.value(node, SH.resultMessage)

        resource, attribute = normalise.attribute_name(
            focus_node, path, data, shapes, report)
        attribute = normalise.layered(attribute, path, component)
        whole = component == 'SPARQLConstraintComponent' and normalise.targets_subjects(source, shapes, report)
        if whole:
            # $this may be an attribute (sh:targetSubjectsOf): the platform raises the SPARQL constraint on the
            # entity, one alert of the shape, whichever attribute it is about and wherever in the shape it is
            # declared (shacl2flink, attribute targets)
            attribute = ''
        value, value_datatype = _value(report.value(node, SH.value))
        found = normalise.owners(source, shapes, report, resource, focus_of)
        for shape in found:
            if isinstance(source, URIRef) and shape != str(source):
                key = (str(focus_node), attribute, component, shape, str(path), value, str(message))
                if key in climbed:
                    continue
                climbed.add(key)
            curie = normalise.curie(shapes, shape)
            if resource is None:
                # Cannot be attributed to an entity. Never silently dropped: it is
                # reported as NOT_EVALUATED so it still appears in the report.
                results.append(Result(
                    resource=str(focus_node), attribute='', component=component,
                    shape=shape or '',

                    severity=severity, status=Status.NOT_EVALUATED,
                    message=str(message or ''), view=view, shape_curie=curie))
                continue

            result = Result(
                resource=resource, attribute=attribute or '',
                component=component,
                shape=shape or '',
                severity=severity, status=Status.VIOLATED,
                message=str(message or ''), view=view, shape_curie=curie,
                cause=_causes(node, data, shapes, report),
                value=value, value_datatype=value_datatype,
                datatypes=_admitted_datatypes(component, source, shapes))
            if whole:
                # Several attributes of one entity are solutions: still one row, as the platform raises one
                # alert of the entity
                if result.key() in merged:
                    index, messages = merged[result.key()]
                    messages.add(result.message)
                    results[index] = _merge(results[index], result, messages)
                    continue
                merged[result.key()] = (len(results), {result.message})
            results.append(result)
    return results


def _merge(first, other, messages):
    """One row of two violations of a node shape's SPARQL constraint on one entity: its messages as the
    compiler writes them -- distinct, sorted, joined with '; ' -- and the causes of both."""
    from dataclasses import replace

    causes = first.cause + tuple(c for c in other.cause if c not in first.cause)
    return replace(first, message='; '.join(sorted(m for m in messages if m)), cause=causes)


def _value(term):
    """(text, declared datatype IRI) of a rejected literal: UNTYPED for one that declares none, which a
    declared xsd:string is not; rdf:langString for a tagged one. ('', '') for anything else."""
    if not isinstance(term, Literal):
        return '', ''
    if term.datatype is not None:
        return str(term), str(term.datatype)
    return str(term), str(RDF.langString) if term.language else UNTYPED


# What a branch of an sh:or may say besides sh:datatype and still be "a datatype": names, messages and
# the like, which constrain nothing. Every other SHACL predicate is a constraint of its own.
NOT_CONSTRAINTS = {SH.datatype, SH.message, SH.name, SH.description, SH.severity, SH.order, SH.group}


def _admitted_datatypes(component, source, shapes):
    """The datatypes a failed sh:datatype admits, or those of the branches of a failed sh:or of
    datatypes. () for any other constraint, and for an sh:or with a branch that is not sh:datatype alone:
    [sh:datatype xsd:integer; sh:maxInclusive 100] also rejects 500, whatever the text says."""
    if source is None:
        return ()
    if component == 'DatatypeConstraintComponent':
        return tuple(sorted(str(d) for d in shapes.objects(source, SH.datatype)))
    if component != 'OrConstraintComponent':
        return ()
    found = []
    for members in shapes.objects(source, SH['or']):
        for branch in Collection(shapes, members):
            datatypes = [str(d) for d in shapes.objects(branch, SH.datatype)]
            constraints = {p for p in shapes.predicates(branch, None)
                           if str(p).startswith(str(SH)) and p not in NOT_CONSTRAINTS}
            if not datatypes or constraints:
                return ()
            found.extend(datatypes)
    return tuple(sorted(set(found)))


def _causes(node, data, shapes, report, depth=0):
    """The inner results behind a result: pyshacl attaches them with sh:detail (for sh:node, the
    violations the node shape found on the referenced entity). Followed recursively, in a stable order."""
    if depth > 8:
        return ()
    causes = []
    for detail in report.objects(node, SH.detail):
        focus = report.value(detail, SH.focusNode)
        path = report.value(detail, SH.resultPath)
        component = normalise.local(report.value(detail, SH.sourceConstraintComponent))
        message = str(report.value(detail, SH.resultMessage) or '')
        resource, attribute = normalise.attribute_name(focus, path, data, shapes, report)
        attribute = normalise.layered(attribute, path, component)
        causes.append(Cause(resource=resource or str(focus), attribute=attribute or '',
                            component=component, message=message))
        causes.extend(_causes(detail, data, shapes, report, depth + 1))
    return tuple(sorted(set(causes), key=lambda c: (c.resource, c.attribute, c.component, c.message)))
