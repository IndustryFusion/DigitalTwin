# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""What the compacted knowledge keeps, and what compaction refuses
(openspec gh-1153-kms-compaction, semforge-sdk/package-compaction).

A knowledge triple is kept when validation can read it: by its predicate
(types, the class hierarchy, a path, a target, a SPARQL query) or as one of
the two facts the shacl2flink compile reads about the shapes' own terms.
"""

import pytest
import rdflib
from rdflib import RDF, RDFS, Literal, URIRef

from semforge.errors import PackageError
from semforge.package.compaction import CompactionRefused, select

EX = rdflib.Namespace('http://example.org/')

PREFIXES = """
@prefix ex: <http://example.org/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ngsi-ld: <https://uri.etsi.org/ngsi-ld/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""

# Declares the prefixes a SPARQL query of the shapes reads.
DECLARE = """
ex:prefixes sh:declare
    [ sh:prefix "ex" ; sh:namespace "http://example.org/"^^xsd:anyURI ] ,
    [ sh:prefix "rdf" ; sh:namespace "http://www.w3.org/1999/02/22-rdf-syntax-ns#"^^xsd:anyURI ] ,
    [ sh:prefix "owl" ; sh:namespace "http://www.w3.org/2002/07/owl#"^^xsd:anyURI ] ,
    [ sh:prefix "ngsi-ld" ; sh:namespace "https://uri.etsi.org/ngsi-ld/"^^xsd:anyURI ] .
"""

# Knowledge with one triple of every kind the tests ask about.
KNOWLEDGE = """
ex:Device a owl:Class ; rdfs:label "Device" ; rdfs:comment "Anything" .
ex:Pump a owl:Class ; rdfs:subClassOf ex:Device ; rdfs:label "Pump" .
ex:CentrifugalPump a owl:Class ; rdfs:subClassOf ex:Pump .
ex:Critical rdfs:label "critical" ; rdfs:comment "Severity" .
ex:servedBy rdfs:domain ex:Device ; rdfs:label "served by" .
ex:Pump ex:isValidFor ex:Water .
ex:pump1 ex:hasPart ex:part1 .
ex:part1 ex:contains ex:part2 .
ex:pump1 ex:servedBy ex:tech1 .
ex:pump1 ex:pipesTo ex:pump2 .
ex:pump2 ex:feeds ex:pump3 .
ex:pump1 ex:nodeId "ns=1;i=5" .
ex:pump1 ex:browseName "Pump1" .
ex:pump1 ex:maxFlow 10 ; ex:minFlow 1 .
"""


def graph(text):
    g = rdflib.Graph()
    g.parse(data=PREFIXES + text, format='turtle')
    return g


def kept(shapes_text, knowledge_text=KNOWLEDGE):
    return select(graph(shapes_text), graph(knowledge_text)).kept


def sparql(query, kind='select'):
    """A node shape with one SPARQL constraint (or rule) holding `query`."""
    if kind == 'rule':
        return DECLARE + f'''
ex:S a sh:NodeShape ; sh:targetClass ex:Pump ;
    sh:rule [ a sh:SPARQLRule ; sh:prefixes ex:prefixes ; sh:construct """{query}""" ] .
'''
    return DECLARE + f'''
ex:S a sh:NodeShape ; sh:targetClass ex:Pump ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:prefixes ex:prefixes ; sh:select """{query}""" ] .
'''


NO_SHAPES = 'ex:S a sh:NodeShape ; sh:targetClass ex:Pump .'


# --- The compacted knowledge keeps types and the class hierarchy ---------------------------------

def test_every_type_and_subclass_triple_is_kept():
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:p ; sh:class ex:Device ] .')
    assert (EX.CentrifugalPump, RDFS.subClassOf, EX.Pump) in g
    assert (EX.Pump, RDFS.subClassOf, EX.Device) in g
    assert all((s, RDF.type, o) in g for s, o in graph(KNOWLEDGE).subject_objects(RDF.type))


# --- ... keeps nothing else ----------------------------------------------------------------------

def test_descriptions_are_dropped():
    g = kept(NO_SHAPES)
    assert (EX.Device, RDFS.comment, Literal('Anything')) not in g
    assert (EX.pump1, EX.nodeId, Literal('ns=1;i=5')) not in g
    assert set(g.predicates()) == {RDF.type, RDFS.subClassOf}


def test_the_counts_are_reported():
    selection = select(graph(NO_SHAPES), graph(KNOWLEDGE))
    assert selection.before == len(graph(KNOWLEDGE))
    assert selection.after == len(selection.kept)


# --- ... keeps the predicates the shapes name ----------------------------------------------------

def test_predicates_of_a_path_expression():
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; '
             'sh:property [ sh:path ( ex:hasPart [ sh:zeroOrMorePath ex:contains ] ) ] .')
    assert (EX.pump1, EX.hasPart, EX.part1) in g
    assert (EX.part1, EX.contains, EX.part2) in g
    assert (EX.pump1, EX.servedBy, EX.tech1) not in g


@pytest.mark.parametrize('path, predicate', [
    ('[ sh:inversePath ex:servedBy ]', EX.servedBy),
    ('[ sh:alternativePath ( ex:browseName ex:nodeId ) ]', EX.nodeId),
    ('[ sh:oneOrMorePath ex:contains ]', EX.contains),
    ('[ sh:zeroOrOnePath ex:hasPart ]', EX.hasPart),
])
def test_predicates_of_every_kind_of_path(path, predicate):
    g = kept(f'ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path {path} ] .')
    assert any(True for _ in g.triples((None, predicate, None)))


@pytest.mark.parametrize('target, predicate', [
    ('sh:targetSubjectsOf', EX.servedBy),
    ('sh:targetObjectsOf', EX.servedBy),
])
def test_predicate_of_a_target(target, predicate):
    g = kept(f'ex:S a sh:NodeShape ; {target} ex:servedBy .')
    assert (EX.pump1, EX.servedBy, EX.tech1) in g


@pytest.mark.parametrize('constraint', ['sh:equals', 'sh:disjoint', 'sh:lessThan', 'sh:lessThanOrEquals'])
def test_predicate_of_a_property_pair_constraint(constraint):
    g = kept(f'ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; '
             f'sh:property [ sh:path ex:minFlow ; {constraint} ex:maxFlow ] .')
    assert (EX.pump1, EX.maxFlow, Literal(10)) in g
    assert (EX.pump1, EX.minFlow, Literal(1)) in g


def test_predicates_of_a_triple_rule():
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:rule [ a sh:TripleRule ; '
             'sh:subject sh:this ; sh:predicate ex:feeds ; sh:object [ sh:path ex:pipesTo ] ] .')
    assert (EX.pump2, EX.feeds, EX.pump3) in g
    assert (EX.pump1, EX.pipesTo, EX.pump2) in g


# --- ... keeps the predicates a SPARQL query names -----------------------------------------------

def test_predicate_read_by_a_sparql_constraint():
    g = kept(sparql('SELECT $this WHERE { ?class ex:isValidFor ?other . }'))
    assert (EX.Pump, EX.isValidFor, EX.Water) in g
    assert (EX.pump1, EX.nodeId, Literal('ns=1;i=5')) not in g


def test_predicates_read_and_written_by_a_sparql_rule():
    g = kept(sparql('CONSTRUCT { ?a ex:feeds ?b } WHERE { ?a ex:pipesTo ?b . }', kind='rule'))
    assert (EX.pump1, EX.pipesTo, EX.pump2) in g
    assert (EX.pump2, EX.feeds, EX.pump3) in g


def test_predicate_of_a_sparql_target():
    shapes = DECLARE + '''
ex:S a sh:NodeShape ;
    sh:target [ a sh:SPARQLTarget ; sh:prefixes ex:prefixes ;
                sh:select "SELECT ?this WHERE { ?this ex:browseName ?n }" ] .
'''
    assert (EX.pump1, EX.browseName, Literal('Pump1')) in kept(shapes)


def test_predicate_of_a_constraint_components_validator():
    shapes = DECLARE + '''
ex:Component a sh:ConstraintComponent ; sh:parameter [ sh:path ex:limit ] ;
    sh:validator [ a sh:SPARQLAskValidator ; sh:prefixes ex:prefixes ; sh:ask "ASK { $this ex:nodeId ?id }" ] .
'''
    assert (EX.pump1, EX.nodeId, Literal('ns=1;i=5')) in kept(shapes)


def test_a_query_written_with_full_iris():
    g = kept(sparql('SELECT $this WHERE { ?a <http://example.org/hasPart> ?b . }'))
    assert (EX.pump1, EX.hasPart, EX.part1) in g


# --- ... keeps what the compile reads about the shapes' terms ------------------------------------

def test_label_of_a_severity():
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:severity ex:Critical .')
    assert (EX.Critical, RDFS.label, Literal('critical')) in g
    assert (EX.Pump, RDFS.label, Literal('Pump')) not in g
    assert (EX.Critical, RDFS.comment, Literal('Severity')) not in g


def test_domain_of_a_target_subjects_of_predicate():
    g = kept('ex:S a sh:NodeShape ; sh:targetSubjectsOf ex:servedBy .')
    assert (EX.servedBy, RDFS.domain, EX.Device) in g
    assert (EX.servedBy, RDFS.label, Literal('served by')) not in g


# --- A variable predicate over the knowledge is refused -------------------------------------------

def test_attribute_pattern_of_an_entity_compacts():
    g = kept(sparql('SELECT $this ?value WHERE { $this ?attribute [ ngsi-ld:hasValue ?value ] . }'))
    assert set(g.predicates()) == {RDF.type, RDFS.subClassOf}


def test_relationship_pattern_of_an_entity_compacts():
    kept(sparql('SELECT $this WHERE { $this ?relationship ?r . ?r ngsi-ld:hasObject ?other . }'))


def test_path_of_a_constraint_component_compacts():
    shapes = DECLARE + '''
ex:Component a sh:ConstraintComponent ; sh:parameter [ sh:path ex:limit ] ;
    sh:validator [ a sh:SPARQLSelectValidator ; sh:prefixes ex:prefixes ;
        sh:select "SELECT $this ?value WHERE { $this $PATH ?value . FILTER (?value > $limit) }" ] .
ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:maxFlow ; ex:limit 5 ] .
'''
    assert (EX.pump1, EX.maxFlow, Literal(10)) in kept(shapes)


def test_variable_predicate_over_the_knowledge_is_refused():
    with pytest.raises(CompactionRefused) as refused:
        kept(sparql('SELECT $this WHERE { ?class ?p ?other . ?other a owl:Class . }'))
    message = str(refused.value)
    assert 'ex:S' in message or 'http://example.org/S' in message
    assert 'variable predicate' in message


def test_an_anchor_in_another_group_does_not_count():
    """The anchor must be in the same group: one in an OPTIONAL does not bound the pattern."""
    with pytest.raises(CompactionRefused):
        kept(sparql('SELECT $this WHERE { $this ?p ?o . OPTIONAL { ?o ngsi-ld:hasValue ?v } }'))


def test_refusal_is_a_package_error():
    assert issubclass(CompactionRefused, PackageError)


# --- NGSI-LD triples in the knowledge stop the attribute exception --------------------------------

def test_ngsild_triple_in_the_knowledge_is_refused():
    knowledge = KNOWLEDGE + 'ex:attr1 ngsi-ld:hasValue 5 .'
    with pytest.raises(CompactionRefused) as refused:
        kept(sparql('SELECT $this WHERE { $this ?attribute [ ngsi-ld:hasValue ?value ] . }'), knowledge)
    assert 'hasValue' in str(refused.value) and 'attr1' in str(refused.value)


def test_ngsild_triple_without_an_attribute_pattern_is_dropped():
    knowledge = KNOWLEDGE + 'ex:attr1 ngsi-ld:hasValue 5 .'
    g = kept(NO_SHAPES, knowledge)
    assert (EX.attr1, URIRef('https://uri.etsi.org/ngsi-ld/hasValue'), Literal(5)) not in g


# --- Constructs whose reads cannot be bounded are refused ----------------------------------------

def test_negated_property_path_is_refused():
    with pytest.raises(CompactionRefused) as refused:
        kept(sparql('SELECT $this WHERE { $this !rdf:type ?o . }'))
    assert 'negated' in str(refused.value)


def test_closed_shape_is_refused():
    with pytest.raises(CompactionRefused) as refused:
        kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:closed true .')
    assert 'closed' in str(refused.value) and 'S' in str(refused.value)


def test_closed_false_is_no_closed_shape():
    kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:closed false .')


def test_query_that_does_not_parse_is_refused():
    with pytest.raises(CompactionRefused) as refused:
        kept(sparql('SELECT $this WHERE { $this ex:p '))
    assert 'parse' in str(refused.value)


# --- A path is followed from nodes it can reach ---------------------------------------------------

LISTS = KNOWLEDGE + '''
ex:pump1 ex:dimensions ( 5 ) .
ex:pump2 ex:dimensions ( 5 ) .
ex:pump1 ex:values ( 1 2 ) .
'''
LIST_PATH = '( [ sh:zeroOrMorePath rdf:rest ] rdf:first )'


def _cells(g):
    return len(list(g.triples((None, RDF.first, None))))


def test_list_cells_under_a_dropped_predicate_are_dropped():
    g = kept(f'ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path {LIST_PATH} ] .', LISTS)
    assert _cells(g) == 0


def test_list_cells_under_a_kept_predicate_are_kept():
    g = kept(f'ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:values ] ; '
             f'sh:property [ sh:path {LIST_PATH} ] .', LISTS)
    assert _cells(g) == 2
    assert len(list(g.triples((None, RDF.rest, None)))) == 2


def test_list_cells_a_query_scans_are_all_kept():
    g = kept(sparql('SELECT $this WHERE { ?cell rdf:first ?value . }'), LISTS)
    assert _cells(g) == 4


def test_a_typed_blank_node_is_a_node_a_path_starts_at():
    knowledge = KNOWLEDGE + '[ a ex:Pump ; ex:nodeId "ns=1;i=9" ] .'
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:nodeId ] .', knowledge)
    assert (None, EX.nodeId, Literal('ns=1;i=9')) in g


def test_an_orphan_blank_node_of_a_path_predicate_is_dropped():
    knowledge = KNOWLEDGE + '[ ex:nodeId "ns=1;i=9" ] .'
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:nodeId ] .', knowledge)
    assert (None, EX.nodeId, Literal('ns=1;i=9')) not in g
    assert (EX.pump1, EX.nodeId, Literal('ns=1;i=5')) in g


def test_a_transitive_path_predicate_is_kept_whole():
    knowledge = KNOWLEDGE + '''
ex:partOf a owl:TransitiveProperty .
ex:a ex:partOf ex:b . [ ex:partOf ex:c ] .
'''
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:partOf ] .', knowledge)
    assert len(list(g.triples((None, EX.partOf, None)))) == 2


# --- Inverse paths are followed from the object ----------------------------------------------------

INVERSE = KNOWLEDGE + '''
[ ex:partOf ex:pump1 ; ex:nodeId "part-a" ] .
ex:part9 ex:partOf ex:pump1 .
'''


def test_inverse_path_to_a_blank_subject_is_kept():
    """`^ex:partOf` from ex:pump1 reaches the blank part: its triple and what it holds stay."""
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; '
             'sh:property [ sh:path ( [ sh:inversePath ex:partOf ] ex:nodeId ) ] .', INVERSE)
    assert len(list(g.triples((None, EX.partOf, EX.pump1)))) == 2
    assert (None, EX.nodeId, Literal('part-a')) in g


def test_forward_then_inverse_sequence():
    knowledge = KNOWLEDGE + '''
ex:pump1 ex:hasPart [ ex:label "p" ] .
[ ex:feeds ex:part1 ] .
'''
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; '
             'sh:property [ sh:path ( ex:hasPart [ sh:inversePath ex:feeds ] ) ] .', knowledge)
    assert (EX.pump1, EX.hasPart, EX.part1) in g
    assert len(list(g.triples((None, EX.feeds, EX.part1)))) == 1


def test_a_predicate_used_both_ways():
    knowledge = KNOWLEDGE + '''
[ ex:partOf ex:pump1 ] .
ex:pump1 ex:partOf [ ex:nodeId "whole" ] .
'''
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; sh:property [ sh:path ex:partOf ] ; '
             'sh:property [ sh:path [ sh:inversePath ex:partOf ] ] ; '
             'sh:property [ sh:path ( ex:partOf ex:nodeId ) ] .', knowledge)
    assert len(list(g.triples((None, EX.partOf, EX.pump1)))) == 1
    assert len(list(g.triples((EX.pump1, EX.partOf, None)))) == 1
    assert (None, EX.nodeId, Literal('whole')) in g


def test_an_inverse_of_an_inverse_is_forward():
    knowledge = KNOWLEDGE + '[ ex:partOf ex:pump1 ] .'
    g = kept('ex:S a sh:NodeShape ; sh:targetClass ex:Pump ; '
             'sh:property [ sh:path [ sh:inversePath [ sh:inversePath ex:partOf ] ] ] .', knowledge)
    assert len(list(g.triples((None, EX.partOf, EX.pump1)))) == 0


# --- Blank nodes no IRI reaches are reported -------------------------------------------------------

def test_list_cells_a_query_keeps_are_reported():
    selection = select(graph(sparql('SELECT $this WHERE { ?cell rdf:first ?value . }')), graph(LISTS))
    assert selection.unreached == 4
    assert select(graph(NO_SHAPES), graph(LISTS)).unreached == 0
