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
"""create_ngsild_models answers its queries with Oxigraph, on one store, and the
attributes query tests the type of a node per branch. Both against how it was
done before: the previous query text, by rdflib's engine, on the graphs copied
into one rdflib Memory graph -- the same rows, literal by literal.

The model holds what could tell the engines apart: a plain string and an
explicit xsd:string, a language string, numbers, booleans, a date, an IRI and a
blank node as values, relationships, lists, JSON, several datasetIds, unit
codes, sub-attributes, untyped subjects and an entity typed by the knowledge.
"""

import collections

import pytest

import create_ngsild_models
import lib.utils as utils

# The attributes query as it was, verbatim: one join of `?a a ?subclass` with
# the UNION of the four attribute kinds.
PREVIOUS_ATTRIBUTES_QUERY = """
# A value that is a blank node (a JSON object, the geometry of a GeoProperty) is no literal: '@blank' (#1097).
# Every sub-attribute (observedAt, datasetId, unitCode) is read from the attribute instance ?attr itself.
# Correlating them through the value instead merged an instance without a datasetId into an instance with
# a datasetId and an equal value: both then carried that datasetId and collapsed into one row.
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX sh: <http://www.w3.org/ns/shacl#>
SELECT DISTINCT (?a as ?entityId) (?b as ?name) (?e as ?type) (IF(bound(?g), IF(isIRI(?g), '@id', '@value'), IF(isIRI(?f), '@id', IF(isBlank(?f), '@blank', '@value'))) as ?nodeType)
(datatype(?f) as ?valueType) (?f as ?hasValue) (?g as ?hasObject) (?h as ?hasValueList) (?i as ?hasJSON) ?observedAt ?index ?unitCode
where {
    ?a a ?subclass .
    {?a ?b ?attr . ?attr ngsild:hasObject ?g .
    VALUES ?e {ngsild:Relationship} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
    }
  UNION
  {
    {?a ?b ?attr . ?attr ngsild:hasValue ?f .
    VALUES ?e {ngsild:Property} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
    }
  }
UNION
  {
    {?a ?b ?attr . ?attr ngsild:hasValueList ?h .
    VALUES ?e {ngsild:ListProperty} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
    }
  }
UNION
  {
    {?a ?b ?attr . ?attr ngsild:hasJSON ?i .
    VALUES ?e {ngsild:JsonProperty} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
    }
  }
}
order by ?observedAt
"""  # noqa: E501

PREFIXES = """
@prefix ex: <http://example.org/> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""

MODEL = PREFIXES + """
ex:e1 a ex:Pump ;
  ex:plain [ a ngsild:Property ; ngsild:hasValue "x" ] ;
  ex:typedString [ a ngsild:Property ; ngsild:hasValue "x"^^xsd:string ] ;
  ex:lang [ a ngsild:Property ; ngsild:hasValue "Pumpe"@de ] ;
  ex:int [ a ngsild:Property ; ngsild:hasValue 42 ; ngsild:unitCode "KEL" ;
           ngsild:observedAt "2026-01-01T00:00:00Z"^^xsd:dateTime ] ;
  ex:int [ a ngsild:Property ; ngsild:hasValue "042"^^xsd:integer ; ngsild:datasetId "urn:ds:2" ] ;
  ex:double [ a ngsild:Property ; ngsild:hasValue 80.0e0 ] ;
  ex:decimal [ a ngsild:Property ; ngsild:hasValue 80.50 ] ;
  ex:bool [ a ngsild:Property ; ngsild:hasValue true ] ;
  ex:boolString [ a ngsild:Property ; ngsild:hasValue "false" ] ;
  ex:date [ a ngsild:Property ; ngsild:hasValue "2020"^^xsd:gYear ] ;
  ex:iri [ a ngsild:Property ; ngsild:hasValue ex:SomeIri ] ;
  ex:json [ a ngsild:Property ; ngsild:hasValue [ ex:a 1 ; ex:b "two" ] ] ;
  ex:quote [ a ngsild:Property ; ngsild:hasValue "it's \\"quoted\\"" ] ;
  ex:empty [ a ngsild:Property ; ngsild:hasValue "" ] ;
  ex:rel [ a ngsild:Relationship ; ngsild:hasObject ex:e2 ;
           ngsild:observedAt "2026-01-02T00:00:00Z"^^xsd:dateTime ] ;
  ex:rel [ a ngsild:Relationship ; ngsild:hasObject ex:e3 ; ngsild:datasetId "urn:ds:1" ] ;
  ex:relLiteral [ a ngsild:Relationship ; ngsild:hasObject "not-an-iri" ] ;
  ex:list [ a ngsild:ListProperty ; ngsild:hasValueList ( 1 "a" true ) ] ;
  ex:jsonProp [ a ngsild:JsonProperty ; ngsild:hasJSON "{\\"k\\": [1, 2]}"^^rdf:JSON ] ;
  ex:parent [ a ngsild:Property ; ngsild:hasValue 1 ;
              ex:child [ a ngsild:Property ; ngsild:hasValue "sub" ;
                         ex:grandchild [ a ngsild:Property ; ngsild:hasValue 3 ] ] ] .
ex:e2 a ex:Motor ;
  ex:plain [ a ngsild:Property ; ngsild:hasValue "x" ; ngsild:datasetId "urn:ds:a" ] ;
  ex:plain [ a ngsild:Property ; ngsild:hasValue "x" ; ngsild:datasetId "urn:ds:b" ] ;
  ex:plain [ a ngsild:Property ; ngsild:hasValue "x" ] .
ex:e3 a ex:Unknown, ex:Pump .
ex:untyped ex:plain [ a ngsild:Property ; ngsild:hasValue "never" ] .
"""

KNOWLEDGE = PREFIXES + """
ex:Pump rdfs:subClassOf ex:Machine . ex:Motor rdfs:subClassOf ex:Machine .
ex:Machine a rdfs:Class .
ex:k1 a ex:Machine ; ex:plain [ ngsild:hasValue "from knowledge" ] .
"""

SHAPES = PREFIXES + """
ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine ;
  sh:property [ sh:path ex:plain ; sh:minCount 1 ;
    sh:property [ sh:path ngsild:hasValue ; sh:in ( "x" 1 true ex:SomeIri ) ] ] ;
  sh:property [ sh:path ex:rel ;
    sh:property [ sh:path ngsild:hasObject ; sh:class ex:Machine ] ] ;
  sh:or ( [ sh:property [ sh:path ex:int ; sh:maxCount 2 ;
                          sh:property [ sh:path ngsild:hasValue ; sh:datatype xsd:integer ] ] ]
          [ sh:property [ sh:path ex:double ;
                          sh:property [ sh:path ngsild:hasValue ; sh:datatype xsd:double ] ] ] ) .
"""


@pytest.fixture
def graphs(tmp_path):
    paths = {}
    for name, text in (('model', MODEL), ('knowledge', KNOWLEDGE), ('shacl', SHAPES)):
        paths[name] = tmp_path / f'{name}.ttl'
        paths[name].write_text(text)
    return {name: utils.load_graph(str(path)) for name, path in paths.items()}


def rows(result, as_text=()):
    return collections.Counter(tuple(str(value) if i in as_text else value for i, value in enumerate(row))
                               for row in result)


# ?nodeType ('@id', '@value', '@blank') is computed by the query: Oxigraph
# returns the string as "@value"^^xsd:string, rdflib as a plain "@value". It
# is only concatenated into the SQL text, where both are the same characters,
# so it is compared as text; every other column term by term.
NODE_TYPE = 3


def test_the_attributes_are_the_same_rows(graphs):
    model, shapes, knowledge = graphs['model'], graphs['shacl'], graphs['knowledge']
    before = rows((model + shapes + knowledge).query(PREVIOUS_ATTRIBUTES_QUERY), as_text=(NODE_TYPE,))
    now = rows(utils.union_graph(model, shapes, knowledge).query(create_ngsild_models.attributes_query),
               as_text=(NODE_TYPE,))
    assert now == before
    # the model's cases are all there, and the untyped subject is not
    names = {str(name) for _, name, *_ in before}
    assert {'http://example.org/typedString', 'http://example.org/lang', 'http://example.org/list',
            'http://example.org/jsonProp', 'http://example.org/child'} <= names
    assert 'never' not in {str(row[5]) for row in before}


def test_the_entity_tables_are_the_same_rows(graphs):
    model, shapes, knowledge = graphs['model'], graphs['shacl'], graphs['knowledge']
    closure = utils.transitive_closure(knowledge)
    query = create_ngsild_models.ngsild_tables_query_noinference
    before = rows((model + closure + shapes).query(query))
    now = rows(utils.union_graph(model, closure, shapes).query(query))
    assert now == before
    assert before


def test_union_graph_copies_every_triple_blank_nodes_included(graphs):
    model, shapes, knowledge = graphs['model'], graphs['shacl'], graphs['knowledge']
    union = utils.union_graph(model, shapes, knowledge)
    assert set(union) == set(model) | set(shapes) | set(knowledge)
    memory = utils.union_graph(model + shapes)    # a Memory graph is added with +=
    assert set(memory) == set(model) | set(shapes)
