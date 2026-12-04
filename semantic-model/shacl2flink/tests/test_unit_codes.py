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
"""The unitCode of an attribute as a sub-attribute row (shacl2flink/unit-codes).

A unit rule `[ sh:path ngsi-ld:unitCode ; sh:in ( "KEL" ) ; sh:minCount 1 ]`
is compiled as a constraint on the unitCode sub-attribute row, the SQLite
oracle inserts that row, and the pyshacl comparison carries the unit over live
updates. tests/sql-tests/kms-constraints/test37 runs all three end to end.
"""
import os
import re
import sqlite3
import sys

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import SH

import create_ngsild_models
from lib.shacl_properties_to_sql import UNIT_CODE, translate, unit_code_value_shapes

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pyshacl-compare'))
import compare  # noqa: E402

PREFIXES = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix : <http://example.org/> .
"""
QUERY_PREFIXES = {'sh': 'http://www.w3.org/ns/shacl#', 'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
                  'ngsi-ld': 'https://uri.etsi.org/ngsi-ld/'}
HAS_VALUE = URIRef('https://uri.etsi.org/ngsi-ld/hasValue')
UNIT_RULE = '[ sh:path ngsild:unitCode ; sh:in ( "KEL" "CEL" ) ; sh:minCount 1 ]'
SHAPES = f"""{PREFIXES}
:PumpShape a sh:NodeShape ; sh:targetClass :Pump ;
    sh:property [ sh:path :hasMotorTemperature ; sh:severity :major ;
        sh:property [ sh:path ngsild:hasValue ; sh:datatype xsd:double ] , {UNIT_RULE} ] .
:major rdfs:label "major" .
"""


def unit_shape(g):
    return next(g.subjects(SH.path, UNIT_CODE))


def test_a_unit_rule_gets_the_value_shape_of_a_sub_attribute():
    g = Graph().parse(data=SHAPES, format='turtle')
    shape = unit_shape(g)
    assert unit_code_value_shapes(g) == [shape]
    value_shape = g.value(shape, SH.property)
    assert g.value(value_shape, SH.path) == HAS_VALUE
    assert list(Collection(g, g.value(value_shape, SH['in']))) == [Literal('KEL'), Literal('CEL')]
    # The count stays on the sub-attribute, the code moved.
    assert g.value(shape, SH.minCount) == Literal(1)
    assert g.value(shape, SH['in']) is None
    assert g.value(value_shape, SH.minCount) is None


def test_a_unit_rule_without_value_parameters_gets_a_bare_value_shape():
    g = Graph().parse(data=f"""{PREFIXES}
        :S a sh:NodeShape ; sh:targetClass :C ;
            sh:property [ sh:path :a ; sh:property [ sh:path ngsild:unitCode ; sh:minCount 1 ;
                sh:pattern "^[A-Z0-9]{{2,3}}$" ; sh:message "no unit" ] ] .""", format='turtle')
    shape = unit_shape(g)
    unit_code_value_shapes(g)
    value_shape = g.value(shape, SH.property)
    assert g.value(value_shape, SH.pattern) == Literal('^[A-Z0-9]{2,3}$')
    assert g.value(shape, SH.message) == Literal('no unit')


def test_only_nested_unit_rules_without_a_value_shape_are_rewritten():
    g = Graph().parse(data=f"""{PREFIXES}
        :S a sh:NodeShape ; sh:targetClass :C ;
            sh:property [ sh:path ngsild:unitCode ; sh:minCount 1 ] ,
                [ sh:path :a ; sh:property [ sh:path ngsild:unitCode ;
                    sh:property [ sh:path ngsild:hasValue ; sh:in ( "KEL" ) ] ] ] .""", format='turtle')
    before = len(g)
    assert unit_code_value_shapes(g) == []
    assert len(g) == before


def constraint_rows(sqlite):
    """The rows of constraint_table that name the unitCode sub-attribute."""
    inserts = re.findall(r'INSERT[^;]*constraint_table VALUES[^;]*', sqlite)
    return [row for insert in inserts for row in insert.split('), (')
            if "'https://uri.etsi.org/ngsi-ld/unitCode'" in row]


def test_the_unit_rule_compiles_to_a_sub_attribute_constraint(tmp_path):
    shacl, knowledge = tmp_path / 'shacl.ttl', tmp_path / 'knowledge.ttl'
    shacl.write_text(SHAPES)
    knowledge.write_text(f'{PREFIXES} :Pump a rdfs:Class .')
    sqlite, (_, _, _, value_statementsets, postgres) = translate(str(shacl), str(knowledge), QUERY_PREFIXES)
    rows = constraint_rows(sqlite)
    assert rows, 'the unit rule produced no constraint'
    assert any("'http://example.org/hasMotorTemperature'" in row for row in rows)
    # the count and the list of codes, on the unit row
    assert any("'1'" in row for row in rows)
    assert any('"KEL"^^http://www.w3.org/2001/XMLSchema#string' in row and
               '"CEL"^^http://www.w3.org/2001/XMLSchema#string' in row for row in rows)
    # The severity is the unit rule's own (none given: warning), as SHACL reads it.
    assert all("'warning'" in row for row in rows)
    # The same constraint for Flink and for the Postgres side.
    assert len(constraint_rows('\n'.join(value_statementsets))) == len(rows)
    assert 'https://uri.etsi.org/ngsi-ld/unitCode' in postgres


def test_without_a_unit_rule_no_unit_constraint(tmp_path):
    shacl, knowledge = tmp_path / 'shacl.ttl', tmp_path / 'knowledge.ttl'
    shacl.write_text(f"""{PREFIXES}
        :S a sh:NodeShape ; sh:targetClass :Pump ;
            sh:property [ sh:path :hasSpeed ; sh:property [ sh:path ngsild:hasValue ; sh:datatype xsd:double ] ] .""")
    knowledge.write_text(f'{PREFIXES} :Pump a rdfs:Class .')
    assert constraint_rows(translate(str(shacl), str(knowledge), QUERY_PREFIXES)[0]) == []


MODEL = """[
  {"@context": "https://industryfusion.github.io/contexts/tests/context2.jsonld",
   "id": "urn:u:1", "type": "http://example.org/Pump",
   "http://example.org/hasMotorTemperature": [
     {"type": "Property", "value": 294.65, "unitCode": "KEL", "observedAt": "2026-01-02T09:00:00.000Z"},
     {"type": "Property", "value": 296.15, "unitCode": "CEL", "datasetId": "urn:ds:outlet"}],
   "http://example.org/hasSpeed": {"type": "Property", "value": 12.5}}
]"""


def oracle_rows(tmp_path):
    shacl, knowledge, model = tmp_path / 'shacl.ttl', tmp_path / 'knowledge.ttl', tmp_path / 'model.jsonld'
    shacl.write_text(SHAPES)
    knowledge.write_text(f'{PREFIXES} :Pump a rdfs:Class .')
    model.write_text(MODEL)
    output = tmp_path / 'output'
    create_ngsild_models.main(str(shacl), str(knowledge), str(model), str(output))
    text = (output / 'ngsild-models.sqlite').read_text()
    attributes = text[:text.index(';') + 1]
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE attributes (id, parentId, entityId, name, nodeType, valueType, type, attributeValue, '
                 'datasetId, unitCode, lang, deleted, synced, observedAt, ts)')
    conn.execute(attributes.replace('`attributes`', 'attributes'))
    return conn.execute('SELECT id, parentId, entityId, name, nodeType, valueType, type, attributeValue, datasetId, '
                        'unitCode, observedAt FROM attributes ORDER BY id').fetchall()


def test_the_oracle_inserts_a_unit_row_under_each_attribute_with_a_unit(tmp_path):
    rows = oracle_rows(tmp_path)
    units = [row for row in rows if row[3] == str(UNIT_CODE)]
    attribute = 'urn:u:1\\http://example.org/hasMotorTemperature'
    assert units == [
        (f'{attribute}\\@none\\{UNIT_CODE}\\@none', f'{attribute}\\@none', 'urn:u:1', str(UNIT_CODE), '@value',
         None, 'https://uri.etsi.org/ngsi-ld/Property', 'KEL', '@none', None, '2026-01-02T09:00:00.000Z'),
        (f'{attribute}\\urn:ds:outlet\\{UNIT_CODE}\\@none', f'{attribute}\\urn:ds:outlet', 'urn:u:1',
         str(UNIT_CODE), '@value', None, 'https://uri.etsi.org/ngsi-ld/Property', 'CEL', '@none', None, None)]
    # Every unit row hangs under an attribute row of the model, which keeps its unitCode column.
    by_id = {row[0]: row for row in rows}
    assert [by_id[unit[1]][9] for unit in units] == ['KEL', 'CEL']


def test_the_oracle_inserts_no_unit_row_for_an_attribute_without_a_unit(tmp_path):
    rows = oracle_rows(tmp_path)
    speed = [row for row in rows if row[3] == 'http://example.org/hasSpeed']
    assert len(speed) == 1 and speed[0][9] is None
    assert not any(row[1] == speed[0][0] for row in rows)


def test_a_unit_row_is_valid_sql_with_quotes():
    row = create_ngsild_models.unit_code_row('urn:e\\p\\@none', 'urn:e', "'K''L'", 'CAST(NULL AS STRING)')
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE t (id, parentId, entityId, name, nodeType, valueType, type, attributeValue, '
                 'datasetId, unitCode, lang, deleted, synced, observedAt, ts)')
    conn.execute(f'INSERT INTO t VALUES {row}')
    assert conn.execute('SELECT attributeValue, parentId FROM t').fetchone() == ("K'L", 'urn:e\\p\\@none')


NGSILD = 'https://uri.etsi.org/ngsi-ld/'


def updates(*instances):
    """An entity with instances of one attribute: (observedAt, unitCode or None, datasetId or None)."""
    data = Graph()
    entity, attribute = URIRef('urn:u:1'), URIRef('http://example.org/hasMotorTemperature')
    for observed, unit, dataset in instances:
        node = BNode()
        data.add((entity, attribute, node))
        data.add((node, URIRef(NGSILD + 'observedAt'), Literal(observed)))
        data.add((node, URIRef(NGSILD + 'hasValue'), Literal(observed)))
        if unit is not None:
            data.add((node, URIRef(NGSILD + 'unitCode'), Literal(unit)))
        if dataset is not None:
            data.add((node, URIRef(NGSILD + 'datasetId'), URIRef(dataset)))
    return data, entity, attribute


def kept_units(data, entity, attribute):
    return sorted((str(data.value(node, URIRef(NGSILD + 'hasValue'))), str(data.value(node, compare.UNIT_CODE)))
                  for node in data.objects(entity, attribute))


def test_the_collapse_carries_the_last_unit_over_to_a_live_update():
    data, entity, attribute = updates(('t1', 'KEL', None), ('t2', None, None), ('t3', None, None))
    assert compare.collapse_updates(data) == 2
    assert kept_units(data, entity, attribute) == [('t3', 'KEL')]


def test_the_collapse_keeps_the_unit_of_the_latest_update_and_carries_the_last_one():
    data, entity, attribute = updates(('t1', 'KEL', None), ('t2', 'CEL', None), ('t3', 'DD', None))
    compare.collapse_updates(data)
    assert kept_units(data, entity, attribute) == [('t3', 'DD')]
    data, entity, attribute = updates(('t1', 'KEL', None), ('t2', 'CEL', None), ('t3', None, None))
    compare.collapse_updates(data)
    assert kept_units(data, entity, attribute) == [('t3', 'CEL')]


def test_the_collapse_gives_no_unit_where_there_was_none_and_keeps_datasets_apart():
    data, entity, attribute = updates(('t1', None, None), ('t2', None, None),
                                      ('t1', 'KEL', 'urn:ds:a'), ('t2', None, 'urn:ds:a'),
                                      ('t1', None, 'urn:ds:b'), ('t2', None, 'urn:ds:b'))
    compare.collapse_updates(data)
    assert kept_units(data, entity, attribute) == [('t2', 'KEL'), ('t2', 'None'), ('t2', 'None')]
