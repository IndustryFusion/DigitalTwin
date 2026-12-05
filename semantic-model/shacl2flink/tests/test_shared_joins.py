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
The shared join chain (--shared-joins, lib/shared_joins.py): the property and the relationship statement read
their join chain A1 once for every constraint kind, and report what the classic UNION ALL branches report.
"""
import re
import sqlite3

import pytest

import lib.shacl_properties_to_sql as props

XSD = 'http://www.w3.org/2001/XMLSchema#'
NGSILD = 'https://uri.etsi.org/ngsi-ld/'
PROPERTY = NGSILD + 'Property'
RELATIONSHIP = NGSILD + 'Relationship'

DDL = """
CREATE TABLE `entities` (`id` TEXT, `type` TEXT, `deleted` BOOLEAN, `ts` DEFAULT CURRENT_TIMESTAMP);
CREATE VIEW `entities_view` AS SELECT `type`, `id`, `deleted`, `ts` FROM (SELECT *, ROW_NUMBER() OVER
    (PARTITION BY `id` ORDER BY ts DESC, rowid DESC) AS rownum FROM `entities`)
    WHERE rownum = 1 AND COALESCE(`deleted`, 0) = 0;
CREATE TABLE `attributes` (`id` TEXT, `parentId` TEXT, `entityId` TEXT, `name` TEXT, `nodeType` TEXT,
    `valueType` TEXT, `type` TEXT, `attributeValue` TEXT, `datasetId` TEXT, `unitCode` TEXT, `lang` TEXT,
    `deleted` BOOLEAN, `synced` BOOLEAN, `observedAt` TIMESTAMP(3), `ts` DEFAULT CURRENT_TIMESTAMP);
CREATE VIEW `attributes_view` AS SELECT `type`, `id`, `parentId`, `entityId`, `name`, `nodeType`, `valueType`,
    `attributeValue`, `datasetId`, `unitCode`, `lang`, `deleted`, `synced`, `observedAt`, `ts` FROM (SELECT *,
    ROW_NUMBER() OVER (PARTITION BY `id`,`datasetId` ORDER BY COALESCE(`observedAt`, `ts`) DESC, ts DESC,
    rowid DESC) AS rownum FROM `attributes`) WHERE rownum = 1 AND COALESCE(`deleted`, 0) = 0;
CREATE TABLE `constraint_table` (`id` INTEGER, `operation` TEXT, `circuit_level` INTEGER, `instanceScoped` INTEGER,
    `targetClass` TEXT, `propertyPath` TEXT, `subpropertyPath` TEXT, `subpropertyPath2` TEXT, `propertyClass` TEXT,
    `propertyNodetype` TEXT, `attributeType` TEXT, `maxCount` TEXT, `minCount` TEXT, `severity` TEXT,
    `minExclusive` TEXT, `maxExclusive` TEXT, `minInclusive` TEXT, `maxInclusive` TEXT, `minLength` TEXT,
    `maxLength` TEXT, `pattern` TEXT, `ins` TEXT, `datatypes` TEXT, `hasValue` TEXT, `hasValueType` TEXT,
    `eventName` TEXT, `message` TEXT, PRIMARY KEY(`id`));
CREATE TABLE `constraint_trigger_table` (`resource` TEXT, `event` TEXT, `constraint_id` INTEGER,
    `triggered` BOOLEAN, `severity` TEXT, `text` TEXT, `ts` DEFAULT CURRENT_TIMESTAMP, `instance` TEXT,
    PRIMARY KEY(`resource`,`constraint_id`,`event`,`instance`));
CREATE TABLE `rdf` (`subject` STRING, `predicate` STRING, `object` STRING, `index` INTEGER,
    PRIMARY KEY(`subject`,`predicate`,`index`));
"""

T = 'urn:t:T'
CONSTRAINTS = [
    # id, path, sub path, attribute type, columns
    (1, 'urn:t:pc', None, PROPERTY, {'minCount': '1', 'maxCount': '1'}),
    (2, 'urn:t:num', None, PROPERTY, {'propertyNodetype': '@value', 'minInclusive': '0'}),
    (3, 'urn:t:num', None, PROPERTY, {'propertyNodetype': '@value', 'maxExclusive': '10'}),
    (4, 'urn:t:str', None, PROPERTY, {'propertyNodetype': '@value', 'pattern': '^a'}),
    (5, 'urn:t:str', None, PROPERTY, {'propertyNodetype': '@value',
                                      'ins': f'"abc"^^{XSD}string,"x"^^{XSD}string'}),
    (6, 'urn:t:str', None, PROPERTY, {'propertyNodetype': '@value', 'minLength': '3', 'maxLength': '5'}),
    (7, 'urn:t:num', None, PROPERTY, {'propertyNodetype': '@value', 'datatypes': XSD + 'integer'}),
    (8, 'urn:t:flag', None, PROPERTY, {'propertyNodetype': '@value', 'hasValue': 'on'}),
    (9, 'urn:t:ref', None, PROPERTY, {'propertyNodetype': '@id', 'propertyClass': 'urn:t:C'}),
    (10, 'urn:t:pc', 'urn:t:sub', PROPERTY, {'minCount': '1'}),
    (11, 'urn:t:pc', 'urn:t:sub', PROPERTY, {'propertyNodetype': '@value', 'maxInclusive': '3'}),
    (12, 'urn:t:rel', None, RELATIONSHIP, {'propertyClass': 'urn:t:C', 'minCount': '1', 'maxCount': '1',
                                           'propertyNodetype': '@id'}),
]
ENTITIES = [('urn:t:e1', T), ('urn:t:e2', T), ('urn:t:e3', T), ('urn:t:e4', T),
            ('urn:t:c1', 'urn:t:C'), ('urn:t:d1', 'urn:t:D')]


def attribute(entity, name, value, dataset='@none', node_type='@value', kind=PROPERTY, parent=None,
              value_type=None, deleted=False):
    ident = f'{entity}\\{name}'
    if parent is not None:
        ident = f'{parent}\\{name}'
    return (ident, parent, entity, name, node_type, value_type, kind, value, dataset, deleted)


ATTRIBUTES = [
    # e1 violates nearly everything
    attribute('urn:t:e1', 'urn:t:pc', 'a'),
    attribute('urn:t:e1', 'urn:t:pc', 'b', dataset='urn:ds:2'),
    attribute('urn:t:e1', 'urn:t:num', '-5'),
    attribute('urn:t:e1', 'urn:t:str', 'b'),
    attribute('urn:t:e1', 'urn:t:flag', 'off'),
    attribute('urn:t:e1', 'urn:t:ref', 'urn:t:v2', node_type='@id'),
    attribute('urn:t:e1', 'urn:t:rel', 'urn:t:d1', node_type='@id', kind=RELATIONSHIP),
    attribute('urn:t:e1', 'urn:t:rel', 'urn:t:c1', node_type='@id', kind=RELATIONSHIP, dataset='urn:ds:2'),
    # e2 conforms; a deleted second instance of pc must not count
    attribute('urn:t:e2', 'urn:t:pc', 'a'),
    attribute('urn:t:e2', 'urn:t:pc', 'z', dataset='urn:ds:3', deleted=True),
    attribute('urn:t:e2', 'urn:t:sub', '2', parent='urn:t:e2\\urn:t:pc'),
    attribute('urn:t:e2', 'urn:t:num', '5'),
    attribute('urn:t:e2', 'urn:t:str', 'abc'),
    attribute('urn:t:e2', 'urn:t:flag', 'on'),
    attribute('urn:t:e2', 'urn:t:ref', 'urn:t:v1', node_type='@id'),
    attribute('urn:t:e2', 'urn:t:rel', 'urn:t:c1', node_type='@id', kind=RELATIONSHIP),
    # e3: wrong datatype, wrong node kind, a sub-attribute out of range, a long string
    attribute('urn:t:e3', 'urn:t:pc', 'a'),
    attribute('urn:t:e3', 'urn:t:sub', '7', parent='urn:t:e3\\urn:t:pc'),
    attribute('urn:t:e3', 'urn:t:num', '2.5'),
    attribute('urn:t:e3', 'urn:t:str', 'abcdefg'),
    attribute('urn:t:e3', 'urn:t:rel', 'urn:t:c1', node_type='@value', kind=RELATIONSHIP),
    # e4 has nothing: the counts fire
]


def _regexp(pattern, value):
    """X REGEXP Y as the sqlite3 shell has it: NULL when either is NULL."""
    if pattern is None or value is None:
        return None
    return re.search(pattern, str(value)) is not None


def _alerts(shared, monkeypatch):
    monkeypatch.setattr(props, 'SHARED_JOINS', shared)
    db = sqlite3.connect(':memory:')
    db.create_function('regexp', 2, _regexp)
    db.executescript(DDL)
    columns = ['id', 'targetClass', 'propertyPath', 'subpropertyPath', 'attributeType', 'severity']
    for ident, path, sub, kind, extra in CONSTRAINTS:
        names = columns + list(extra)
        db.execute(f'INSERT INTO constraint_table ({", ".join(names)}) VALUES ({", ".join("?" * len(names))})',
                   [ident, T, path, sub, kind, 'warning'] + list(extra.values()))
    db.executemany('INSERT INTO entities (id, type, deleted) VALUES (?, ?, false)', ENTITIES)
    db.executemany('INSERT INTO attributes (id, parentId, entityId, name, nodeType, valueType, type, '
                   'attributeValue, datasetId, deleted) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', ATTRIBUTES)
    db.executemany('INSERT INTO rdf VALUES (?, ?, ?, 0)', [
        ('<urn:t:v1>', '<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>', '<urn:t:C>'),
        ('<urn:t:C>', '<http://www.w3.org/2000/01/rdf-schema#subClassOf>', '<urn:t:C>'),
        ('<urn:t:D>', '<http://www.w3.org/2000/01/rdf-schema#subClassOf>', '<urn:t:D>')])
    for create in (props.create_relationship_sql, props.create_property_sql):
        sqlite, _ = create()
        db.executescript(sqlite)
    return sorted(db.execute('SELECT resource, event, constraint_id, triggered, severity, text, instance '
                             'FROM constraint_trigger_table'))


def test_shared_reports_what_the_branches_report(monkeypatch):
    classic = _alerts(False, monkeypatch)
    shared = _alerts(True, monkeypatch)
    assert shared == classic
    kinds = {event.split('(')[0] for _, event, *_ in classic}
    assert kinds >= {'CountConstraintComponent', 'MinInclusiveConstraintComponent',
                     'MaxInclusiveConstraintComponent', 'PatternConstraintComponent', 'InConstraintComponent',
                     'MinLengthConstraintComponent', 'MaxLengthConstraintComponent', 'DatatypeConstraintComponent',
                     'HasValueConstraintComponent', 'ClassConstraintComponent', 'NodeKindConstraintComponent'}, kinds
    assert not any(resource == 'urn:t:e2' for resource, *_ in classic), classic


def _statements(shared, monkeypatch, focus=False):
    monkeypatch.setattr(props, 'SHARED_JOINS', shared)
    return [props.create_relationship_sql(focus), props.create_property_sql(focus)]


@pytest.mark.parametrize('focus', [False, True])
def test_the_chain_has_one_consumer(monkeypatch, focus):
    classic_statements = _statements(False, monkeypatch, focus)
    shared_statements = _statements(True, monkeypatch, focus)
    for (_, classic_flink), (sqlite, flink) in zip(classic_statements, shared_statements):
        branches = classic_flink.count('FROM A1')
        assert branches > 1
        for statement in (sqlite, flink):
            assert statement.count('FROM A1') == 1
            consumer = re.sub(r'SELECT \d+ AS kind( UNION ALL)?', '', statement.split('V AS (', 1)[1])
            assert 'UNION ALL' not in consumer
            # every event of the classic branches is still produced
            for event in set(re.findall(r"'(\w+ConstraintComponent)\(", classic_flink)):
                assert f"'{event}(" in statement, event
        # Flink fans out through a correlated UNNEST built from the row (a stateless Correlate); an array of
        # constants would be planned as a cross join through a single-parallelism exchange.
        array = flink.split('UNNEST(ARRAY[', 1)[1].split(']) AS K(kind)', 1)[0]
        assert array.count('ELSE CAST(NULL AS INTEGER) END') == branches
        assert 'UNNEST' not in sqlite
        assert 'STATE_TTL' not in flink


def test_classic_on_request(monkeypatch):
    for sqlite, flink in _statements(False, monkeypatch):
        assert 'V AS (' not in flink and 'UNNEST' not in flink
        assert 'UNION ALL' in flink


@pytest.mark.parametrize('env, expected', [(None, True), ('1', True), ('0', False), ('false', False)])
def test_shared_by_default_and_switchable_by_environment(monkeypatch, env, expected):
    import importlib
    if env is None:
        monkeypatch.delenv('SHACL2FLINK_SHARED_JOINS', raising=False)
    else:
        monkeypatch.setenv('SHACL2FLINK_SHARED_JOINS', env)
    try:
        assert importlib.reload(props).SHARED_JOINS is expected
    finally:
        monkeypatch.delenv('SHACL2FLINK_SHARED_JOINS', raising=False)
        importlib.reload(props)


@pytest.mark.parametrize('flag, expected', [([], True), (['--shared-joins'], True), (['--no-shared-joins'], False)])
def test_the_generator_flag_switches_back(monkeypatch, flag, expected):
    import create_sql_checks_from_shacl as checks
    monkeypatch.setattr(props, 'SHARED_JOINS', True)
    checks.apply_shared_joins(checks.parse_args(flag + ['shacl.ttl', 'knowledge.ttl']))
    assert props.SHARED_JOINS is expected


def test_the_plan_counter_finds_one_shared_aggregate_per_statement():
    import shared_join_statements as counter
    plan = {'plan': {'nodes': [
        {'description': 'GroupAggregate(groupBy=[resource, kind, constraint_id, event, instance], select=[…])'},
        {'description': 'Join(joinType=[InnerJoin]) -&gt; GroupAggregate(groupBy=[this, kind, constraint_id], …)'},
        {'description': 'GroupAggregate(groupBy=[resource, constraint_id, event], select=[…])'},
        {'description': 'Join(joinType=[LeftOuterJoin], where=[(kind = 1)], select=[…])'}]}}
    assert counter.shared_statements(plan) == 2
