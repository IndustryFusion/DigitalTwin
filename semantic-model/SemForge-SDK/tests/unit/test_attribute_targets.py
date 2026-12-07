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

"""A SPARQL constraint whose $this is an attribute: sh:targetSubjectsOf <sub-attribute>.

pyshacl's focus node is the attribute, a blank node, at any depth. The platform (shacl2flink, attribute targets)
raises the constraint on the entity holding it, one alert of the node shape: the report says the same, a
violation or a conformance of the entity, never of a blank node or of an attribute.
"""

from rdflib import BNode, Graph, URIRef

from semforge.validate.applicable import enumerate_pairs
from semforge.validate.normalise import attribute_focus
from semforge.validate.orchestrator import validate_graphs
from semforge.validate.results import Status

EX = 'https://example.org/'
SHAPES = '''@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/> .
ex:Range a sh:NodeShape ; sh:targetSubjectsOf ex:range ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "{?attribute} above" ; sh:select """
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX ex: <https://example.org/>
SELECT $this ?attribute WHERE {
    ?owner ?attribute $this .
    $this ngsild:hasValue ?v .
    $this ex:range [ ngsild:hasValue ?high ] .
    FILTER(?v > ?high)
}""" ] .
'''
DATA = '''@prefix ex: <https://example.org/> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
ex:above a ex:T ; ex:temperature [ ngsild:hasValue 5 ; ex:range [ ngsild:hasValue 4 ] ] .
ex:inside a ex:T ; ex:temperature [ ngsild:hasValue 3 ; ex:range [ ngsild:hasValue 4 ] ] .
ex:nested a ex:T ; ex:temperature [ ngsild:hasValue 9 ;
    ex:pressure [ ngsild:hasValue 5 ; ex:range [ ngsild:hasValue 4 ] ] ] .
ex:nestedinside a ex:T ; ex:temperature [ ngsild:hasValue 9 ;
    ex:pressure [ ngsild:hasValue 3 ; ex:range [ ngsild:hasValue 4 ] ] ] .
ex:both a ex:T ; ex:temperature [ ngsild:hasValue 5 ; ex:range [ ngsild:hasValue 4 ] ;
    ex:pressure [ ngsild:hasValue 5 ; ex:range [ ngsild:hasValue 4 ] ] ] .
ex:none a ex:T ; ex:temperature [ ngsild:hasValue 9 ] .
'''


def graph(text):
    return Graph().parse(data=text, format='turtle')


def test_the_results_are_the_entities_at_any_depth():
    report = validate_graphs(graph(DATA), graph(SHAPES))
    mine = [r for r in report.results if r.shape == EX + 'Range']
    status = {}
    for r in mine:
        assert r.attribute == '' and r.component == 'SPARQLConstraintComponent'
        status.setdefault(r.resource, set()).add(r.status)
    assert status == {EX + 'above': {Status.VIOLATED}, EX + 'nested': {Status.VIOLATED},
                      EX + 'both': {Status.VIOLATED},
                      EX + 'inside': {Status.CONFORMANT}, EX + 'nestedinside': {Status.CONFORMANT}}


def test_one_row_per_entity_however_many_attributes_violate():
    # ex:both has two violating attributes: one row, as the platform raises one alert of the entity, with
    # the messages as the compiler writes them (distinct, sorted, '; ')
    report = validate_graphs(graph(DATA), graph(SHAPES))
    both = [r for r in report.results if r.shape == EX + 'Range' and r.resource == EX + 'both']
    assert len(both) == 1
    assert both[0].status is Status.VIOLATED
    assert both[0].message == f'{EX}pressure above; {EX}temperature above'
    keys = [r.key() for r in report.results]
    assert len(keys) == len(set(keys))


PREFIXES = '''@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
'''
SELECT = '''[ a sh:SPARQLConstraint ; sh:message "{?attribute} above" ; sh:select """
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX ex: <https://example.org/>
SELECT $this ?attribute WHERE { ?owner ?attribute $this . $this ngsild:hasValue ?v .
    $this ex:range [ ngsild:hasValue ?high ] . FILTER(?v > ?high) }""" ]'''
MIXED_DATA = PREFIXES + '''ex:m a ex:T ; ex:temperature [ ngsild:hasValue 5 ; ex:range [ ngsild:hasValue 4 ] ] ;
    ex:pressure [ ngsild:hasValue 3 ; ex:range [ ngsild:hasValue 4 ] ] .
'''


def _rows(shapes, data):
    report = validate_graphs(graph(data), graph(PREFIXES + shapes))
    return report, {(r.resource, r.attribute, r.component, r.status) for r in report.results}


def test_the_property_constraints_of_an_attribute_focus_are_its_entitys():
    # a property constraint of the same shape: named after the attribute that is the focus, for its entity,
    # predicted by the enumerator (no drift), never a row of a blank node
    report, rows = _rows('ex:Range a sh:NodeShape ; sh:targetSubjectsOf ex:range ; '
                         'sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 4 ] ; sh:sparql '
                         + SELECT + ' .', MIXED_DATA)
    assert report.complete and not report.diagnostics
    assert rows == {(EX + 'm', '', 'SPARQLConstraintComponent', Status.VIOLATED),
                    (EX + 'm', 'temperature', 'MaxInclusiveConstraintComponent', Status.VIOLATED),
                    (EX + 'm', 'pressure', 'MaxInclusiveConstraintComponent', Status.CONFORMANT)}
    pairs, _ = enumerate_pairs(graph(PREFIXES + 'ex:Range a sh:NodeShape ; sh:targetSubjectsOf ex:range ; '
                                     'sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 4 ] .'),
                               graph(MIXED_DATA))
    assert {p[:3] for p in pairs} == {(EX + 'm', 'temperature', 'MaxInclusiveConstraintComponent'),
                                      (EX + 'm', 'pressure', 'MaxInclusiveConstraintComponent')}


def test_a_sparql_constraint_in_a_property_shape_is_the_node_shapes():
    nested = SELECT.replace('$this ngsild:hasValue ?v', '$this $PATH ?v')
    shapes = ('ex:Range a sh:NodeShape ; sh:targetSubjectsOf ex:range ; '
              'sh:property [ sh:path ngsild:hasValue ; sh:sparql ' + nested + ' ] .')
    report, rows = _rows(shapes, MIXED_DATA)
    assert report.complete and not report.diagnostics
    assert rows == {(EX + 'm', '', 'SPARQLConstraintComponent', Status.VIOLATED)}
    inside = MIXED_DATA.replace('hasValue 5', 'hasValue 1')
    report, rows = _rows(shapes, inside)
    assert report.complete and not report.diagnostics
    assert rows == {(EX + 'm', '', 'SPARQLConstraintComponent', Status.CONFORMANT)}


def test_the_enumerator_names_the_entity():
    pairs, inapplicable = enumerate_pairs(graph(SHAPES), graph(DATA))
    assert not inapplicable
    names = ('above', 'inside', 'nested', 'nestedinside', 'both')
    assert {resource for resource, *_ in pairs} == {EX + n for n in names}


def test_only_a_sparql_result_of_an_attribute_focus():
    shapes = graph(SHAPES)
    shape = URIRef(EX + 'Range')
    node = BNode()
    assert attribute_focus(node, shape, 'SPARQLConstraintComponent', shapes)
    assert not attribute_focus(node, shape, 'MinCountConstraintComponent', shapes)
    assert not attribute_focus(shape, shape, 'SPARQLConstraintComponent', shapes)   # an entity, no blank node
    other = graph('@prefix sh: <http://www.w3.org/ns/shacl#> . <https://example.org/S> a sh:NodeShape ; '
                  'sh:targetClass <https://example.org/T> .')
    assert not attribute_focus(node, URIRef(EX + 'S'), 'SPARQLConstraintComponent', other)
