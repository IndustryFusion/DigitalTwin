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
"""ifn:jsonNumber in SemForge's SPARQL: the results shacl2flink specifies."""
import json

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD

import semforge  # noqa: F401 -- installs the platform's functions
from semforge.sparql.functions import java_double_text, json_number

RANGE = {'xsd:Body': {'xsd:Range': {'xsd:Low': 0.0, 'xsd:High': 400.0}}}


@pytest.mark.parametrize('value, text', [
    (400, '400.0'), (4e2, '400.0'), (0.5, '0.5'), (-2, '-2.0'), (0.0, '0.0'),
    (1e8, '1.0E8'), (1e-4, '1.0E-4'), (1e7, '1.0E7'), (9999999.0, '9999999.0'),
    (0.001, '0.001'), (12345678.9, '1.23456789E7'), (-3e21, '-3.0E21'),
])
def test_numbers_are_written_as_java_writes_a_double(value, text):
    assert java_double_text(float(value)) == text


@pytest.mark.parametrize('document, keys, number', [
    (RANGE, ['xsd:Body', 'xsd:Range', 'xsd:High'], 400.0),
    ({'a': 400}, ['a'], 400.0),
    ({'a': '4e2'}, ['a'], 400.0),
    ({'a': ' 4'}, ['a'], None),          # not a number as shacl2flink reads one
    (RANGE, ['xsd:Body', 'xsd:Range', 'xsd:Missing'], None),
    (RANGE, ['xsd:Body', 'xsd:Range'], None),
    ({'a': 'abc'}, ['a'], None),
    ({'a': True}, ['a'], None),
    ({'a': None}, ['a'], None),
])
def test_a_number_is_read_by_its_keys(document, keys, number):
    assert json_number(json.dumps(document), keys) == number


def test_no_json_gives_nothing():
    assert json_number('{not json', ['a']) is None
    assert json_number('[1, 2]', ['a']) is None


def _bind(json_text, *keys):
    query = ('PREFIX ifn: <https://industry-fusion.com/functions/v0.9/> '
             'SELECT ?j ?n ?t WHERE { VALUES ?j { ' + Literal(json_text).n3() + ' } '
             'BIND(ifn:jsonNumber(?j, ' +
             ', '.join(f'"{k}"' for k in keys) + ') AS ?n) BIND(STR(?n) AS ?t) }')
    rows = list(Graph().query(query))
    return rows[0][1:]


def test_sparql_binds_the_number_and_its_text():
    number, text = _bind(json.dumps({'a': 4e2}), 'a')
    assert number.datatype == XSD.double and number.toPython() == 400.0
    assert str(text) == '400.0'
    number, text = _bind(json.dumps({'a': 1e8}), 'a')
    assert str(text) == '1.0E8'


def test_sparql_leaves_a_missing_number_unbound():
    number, text = _bind(json.dumps({'a': {}}), 'a', 'b')
    assert number is None and text is None


SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <http://example.com/> .
ex:RangeShape a sh:NodeShape ;
    sh:targetClass ex:Thing ;
    sh:sparql [ a sh:SPARQLConstraint ;
        sh:message "out of range" ;
        sh:select \"\"\"
PREFIX ifn: <https://industry-fusion.com/functions/v0.9/>
PREFIX ex: <http://example.com/>
SELECT $this WHERE {
    $this ex:value ?v ; ex:range ?j .
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low") AS ?low)
    BIND(ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High") AS ?high)
    FILTER((BOUND(?low) && ?v < ?low) || (BOUND(?high) && ?v > ?high))
}\"\"\" ] .
"""


def _conforms(value, range_):
    from pyshacl import validate

    data = Graph()
    thing = URIRef('http://example.com/thing')
    data.add((thing, URIRef('http://www.w3.org/1999/02/22-rdf-syntax-ns#type'),
              URIRef('http://example.com/Thing')))
    data.add((thing, URIRef('http://example.com/value'), Literal(value)))
    data.add((thing, URIRef('http://example.com/range'), Literal(json.dumps(range_))))
    conforms, _, _ = validate(data, shacl_graph=Graph().parse(data=SHAPES, format='turtle'))
    return conforms


def test_a_bound_that_is_missing_leaves_that_side_open():
    only_high = {'xsd:Body': {'xsd:Range': {'xsd:High': 400.0}}}
    assert _conforms(-1000.0, only_high)
    assert not _conforms(401.0, only_high)
    assert _conforms(400.0, RANGE) and not _conforms(-0.5, RANGE)
