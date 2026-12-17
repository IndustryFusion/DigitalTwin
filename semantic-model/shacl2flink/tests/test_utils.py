#
# Copyright (c) 2022 Intel Corporation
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

import io
import os.path
from unittest.mock import patch
import lib.utils as utils
import lib.sparql_ladder as sparql_ladder
import lib.sparql_to_sql as sparql_to_sql
import rdflib
import ruamel.yaml
from rdflib import Graph, Namespace, RDF, RDFS, OWL, Literal, XSD, BNode


def test_check_dns_name():
    result = utils.check_dns_name('name')
    assert result is True
    result = utils.check_dns_name('name_')
    assert result is False


def test_camelcase_to_sname_case():
    result = utils.camelcase_to_snake_case('CamelCase')
    assert result == 'camel_case'


@patch('lib.utils.camelcase_to_snake_case')
def test_class_to_obj_name(mock):
    mock.return_value = "snake_case"
    result = utils.class_to_obj_name('')
    assert result == "snake-case"


@patch('lib.utils.class_to_obj_name')
@patch('lib.utils.check_dns_name')
def test_create_yaml_table(mock_check, mock_class):
    mock_check.return_value = True
    mock_class.return_value = 'object'
    result = utils.create_yaml_table('name', 'connector', ['table'],
                                     'primary_key', 'kafka', 'value')
    assert result == {'apiVersion': 'industry-fusion.com/v1alpha2',
                      'kind': 'BeamSqlTable',
                      'metadata': {'name': 'object'},
                      'spec': {
                          'name': 'name',
                          'connector': 'connector',
                          'fields': ['table'],
                          'kafka': 'kafka',
                          'value': 'value',
                          'primaryKey': 'primary_key'
                      }}
    result = utils.create_yaml_table('name', 'connector', ['table'], None,
                                     'kafka', 'value')
    assert result == {'apiVersion': 'industry-fusion.com/v1alpha2',
                      'kind': 'BeamSqlTable',
                      'metadata': {'name': 'object'},
                      'spec': {
                          'name': 'name',
                          'connector': 'connector',
                          'fields': ['table'],
                          'kafka': 'kafka',
                          'value': 'value'
                      }}


@patch('lib.utils.class_to_obj_name')
@patch('lib.utils.check_dns_name')
def test_create_yaml_table_exception(mock_check, mock_class):
    mock_check.return_value = False
    mock_class.return_value = 'object'
    try:
        utils.create_yaml_table('name', 'connector', ['table'], 'primary_key',
                                'kafka', 'value')
        assert False
    except utils.DnsNameNotCompliant:
        assert True


def test_create_sql_table():
    result = utils.create_sql_table('name', [{'field': 'type'}], ['field'])
    assert result == 'DROP TABLE IF EXISTS `name`;\nCREATE TABLE `name` \
(\n`field` type,\nPRIMARY KEY(`field`)\n);\n'
    result = utils.create_sql_table('name', [{'field': 'type',
                                    'watermark': 'mark'}], None)
    assert result == 'DROP TABLE IF EXISTS `name`;\nCREATE TABLE `name` \
(\n`field` type);\n'
    result = utils.create_sql_table('name', [{'field': 'type', 'timestamp':
                                    'timestamp metadata'}], None,
                                    utils.SQL_DIALECT.SQLITE)
    assert result == 'DROP TABLE IF EXISTS `name`;\nCREATE TABLE `name` \
(\n`field` type,\n`timestamp` DEFAULT CURRENT_TIMESTAMP);\n'
    result = utils.create_sql_table('name', [{'field': 'type', 'timestamp':
                                    'timestamp metadata'}], None,
                                    utils.SQL_DIALECT.SQL)
    assert result == 'DROP TABLE IF EXISTS `name`;\nCREATE TABLE `name` \
(\n`field` type,\n`timestamp` TIMESTAMP(3));\n'
    # the Kafka offset: Flink only, SQLite has its rowid
    table = [{'field': 'type'}, {'offset': 'BIGINT METADATA VIRTUAL'}]
    result = utils.create_sql_table('name', table, None, utils.SQL_DIALECT.SQLITE)
    assert result == 'DROP TABLE IF EXISTS `name`;\nCREATE TABLE `name` \
(\n`field` type);\n'
    result = utils.create_sql_table('name', table, None, utils.SQL_DIALECT.SQL)
    assert '`offset` BIGINT METADATA VIRTUAL' in result


@patch('lib.utils.class_to_obj_name')
@patch('lib.utils.check_dns_name')
def test_create_yaml_view(mock_check, mock_class):
    mock_check.return_value = True
    mock_class.return_value = 'object'
    result = utils.create_yaml_view('name', [{'fieldname': 'type'}])
    assert result == {'apiVersion': 'industry-fusion.com/v1alpha1',
                      'kind': 'BeamSqlView',
                      'metadata': {'name': 'object-view'},
                      'spec': {
                          'name': 'name_view',
                          'sqlstatement': 'SELECT `type`,\
\n `fieldname` FROM (\
\n  SELECT *,\
\nROW_NUMBER() OVER (PARTITION BY \
\nORDER BY ts DESC) AS rownum\nFROM `name` )\
\nWHERE rownum = 1'
                      }}
    result = utils.create_yaml_view('name', [{'fieldname': 'type'}, ])
    assert result == {'apiVersion': 'industry-fusion.com/v1alpha1',
                      'kind': 'BeamSqlView',
                      'metadata': {'name': 'object-view'},
                      'spec': {
                          'name': 'name_view',
                          'sqlstatement': 'SELECT `type`,\
\n `fieldname` FROM (\
\n  SELECT *,\
\nROW_NUMBER() OVER (PARTITION BY \
\nORDER BY ts DESC) AS rownum\
\nFROM `name` )\
\nWHERE rownum = 1'
                      }}


def test_create_sql_view():
    result = utils.create_sql_view('table_name', [{'fieldname': 'type'}])
    assert result == 'DROP VIEW IF EXISTS `table_name_view`;\
\nCREATE VIEW `table_name_view` AS\
\nSELECT `type`,\
\n`fieldname` FROM (\
\n  SELECT *,\
\nROW_NUMBER() OVER (PARTITION BY \
\nORDER BY ts DESC, rowid DESC) AS rownum\
\nFROM `table_name` )\
\nWHERE rownum = 1;\n'

    result = utils.create_sql_view('table_name', [{'fieldname': 'type'},
                                   {'id': 'id'}, {'type': 'type'}])
    assert result == 'DROP VIEW IF EXISTS `table_name_view`;\
\nCREATE VIEW `table_name_view` AS\
\nSELECT `type`,\
\n`fieldname`,\
\n`id` FROM (\
\n  SELECT *,\
\nROW_NUMBER() OVER (PARTITION BY \
\nORDER BY ts DESC, rowid DESC) AS rownum\
\nFROM `table_name` )\
\nWHERE rownum = 1;\n'


def test_create_statementmap():
    result = utils.create_statementmap('object', 'table_object', 'view',
                                       ['namespace/configmap'])
    assert result == {
        'apiVersion': 'industry-fusion.com/v1alpha4',
        'kind': 'BeamSqlStatementSet',
        'metadata': {
            'name': 'object'
        },
        'spec': {
            'tables': 'table_object',
            'views': 'view',
            'sqlsettings': [
                {"table.exec.sink.upsert-materialize": "auto"},
                {"table.exec.mini-batch.enabled": "true"},
                {"table.exec.mini-batch.allow-latency": "{{ .Values.flink.miniBatchLatencyMilliseconds }} ms"},
                {"execution.buffer-timeout.interval": "{{ .Values.flink.networkBufferTimeoutMilliseconds }} ms"},
                {"table.exec.mini-batch.size": "1000"},
                {"table.optimizer.agg-phase-strategy": "ONE_PHASE"},
                {"table.optimizer.reuse-optimize-block-with-digest-enabled": "true"},
                {"table.exec.source.cdc-events-duplicate": "true"},
                {"execution.savepoint.ignore-unclaimed-state": "true"},
                {"pipeline.object-reuse": "true"},
                {"parallelism.default": "{{ .Values.flink.defaultParalellism }}"},
                {"table.exec.source.idle-timeout": "0 ms"},
                {"state.backend": "rocksdb"},
                {"state.backend.rocksdb.writebuffer.size": "4 mb"},
                {"state.backend.rocksdb.use-bloom-filter": "true"},
                {"state.backend.rocksdb.predefined-options": "SPINNING_DISK_OPTIMIZED_HIGH_MEM"},
                {"state.backend.incremental": "true"},
                {"state.backend.rocksdb.checkpoint.transfer.thread.num": "1"}
            ],
            'sqlstatementmaps': ['namespace/configmap'],
            'updateStrategy': 'none'
        }
    }

    result = utils.create_statementmap('object', 'table_object', 'view',
                                       ['namespace/configmap'], enable_checkpointing=True, refresh_interval="12h")

    assert result == {
        'apiVersion': 'industry-fusion.com/v1alpha4',
        'kind': 'BeamSqlStatementSet',
        'metadata': {
            'name': 'object'
        },
        'spec': {
            'tables': 'table_object',
            'refreshInterval': '12h',
            'views': 'view',
            'sqlsettings': [
                {"table.exec.sink.upsert-materialize": "auto"},
                {"table.exec.mini-batch.enabled": "true"},
                {"table.exec.mini-batch.allow-latency": "{{ .Values.flink.miniBatchLatencyMilliseconds }} ms"},
                {"execution.buffer-timeout.interval": "{{ .Values.flink.networkBufferTimeoutMilliseconds }} ms"},
                {"table.exec.mini-batch.size": "1000"},
                {"table.optimizer.agg-phase-strategy": "ONE_PHASE"},
                {"table.optimizer.reuse-optimize-block-with-digest-enabled": "true"},
                {"table.exec.source.cdc-events-duplicate": "true"},
                {"execution.savepoint.ignore-unclaimed-state": "true"},
                {"pipeline.object-reuse": "true"},
                {"parallelism.default": "{{ .Values.flink.defaultParalellism }}"},
                {"table.exec.source.idle-timeout": "0 ms"},
                {"state.backend": "rocksdb"},
                {"state.backend.rocksdb.writebuffer.size": "4 mb"},
                {"state.backend.rocksdb.use-bloom-filter": "true"},
                {"state.backend.rocksdb.predefined-options": "SPINNING_DISK_OPTIMIZED_HIGH_MEM"},
                {"state.backend.incremental": "true"},
                {"state.backend.rocksdb.checkpoint.transfer.thread.num": "1"},
                {"execution.checkpointing.interval": "{{ .Values.flink.checkpointInterval }}"}
            ],
            'sqlstatementmaps': ['namespace/configmap'],
            'updateStrategy': 'none'
        }
    }


@patch('lib.utils.class_to_obj_name')
@patch('lib.utils.check_dns_name')
def test_create_yaml_view_materializes_rowtime(mock_check, mock_class):
    """The view outputs its table's rowtime as a plain TIMESTAMP(3), so no time
    attribute reaches sub-plans shared by digest reuse; the Rank still orders by it."""
    mock_check.return_value = True
    mock_class.return_value = 'object'
    table = [{'id': 'STRING'}, {'type': 'STRING'},
             {'ts': "TIMESTAMP(3) METADATA FROM 'timestamp'"},
             {'watermark': 'FOR `ts` AS `ts`'}]
    sql = utils.create_yaml_view('name', table, ['id'])['spec']['sqlstatement']
    assert 'CAST(`ts` AS TIMESTAMP(3)) AS `ts`' in sql
    assert 'ORDER BY ts DESC, `id`' in sql
    # with a Kafka offset, the offset breaks the tie and is not projected
    table = table[:3] + [{'offset': 'BIGINT METADATA VIRTUAL'}] + table[3:]
    sql = utils.create_yaml_view('name', table, ['id'])['spec']['sqlstatement']
    assert 'ORDER BY ts DESC, `offset` DESC)' in sql
    assert '`offset`' not in sql.split('FROM (')[0]
    table = [{'id': 'STRING'}, {'ts': 'TIMESTAMP(3)'}]
    sql = utils.create_yaml_view('name', table, ['id'])['spec']['sqlstatement']
    assert 'CAST(' not in sql and ' `ts` FROM' in sql


def _render_backend(text, backend):
    """The statementset as helm renders it for flink.stateBackend=backend,
    emulating the one if/else block dump_statementmap writes."""
    lines, branch = [], None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('{{- if eq (toString .Values.flink.stateBackend) "hashmap" }}'):
            branch = 'hashmap'
        elif stripped == '{{- else }}':
            branch = 'rocksdb'
        elif stripped == '{{- end }}':
            branch = None
        elif branch is None or branch == backend:
            lines.append(line)
    return ruamel.yaml.YAML(typ='safe').load('\n'.join(lines))


def _dump(statementset):
    stream = io.StringIO()
    utils.dump_statementmap(statementset, stream)
    return stream.getvalue()


ROCKSDB = [
    {"state.backend": "rocksdb"},
    {"state.backend.rocksdb.writebuffer.size": "4 mb"},
    {"state.backend.rocksdb.use-bloom-filter": "true"},
    {"state.backend.rocksdb.predefined-options": "SPINNING_DISK_OPTIMIZED_HIGH_MEM"},
    {"state.backend.incremental": "true"},
    {"state.backend.rocksdb.checkpoint.transfer.thread.num": "1"}
]
CHECKPOINT = {"execution.checkpointing.interval": "{{ .Values.flink.checkpointInterval }}"}


def test_backend_from_values_renders_rocksdb_as_before():
    """The default (rocksdb) render is exactly the statementset use_rocksdb
    writes, so a running validation's fingerprint does not change."""
    for checkpointing in (False, True):
        before = utils.create_statementmap('shacl-validation', ['t'], ['v'], ['ns/cm'], checkpointing)
        text = _dump(utils.create_statementmap('shacl-validation', ['t'], ['v'], ['ns/cm'], checkpointing,
                                               backend_from_values=True))
        assert utils.STATE_BACKEND_MARKER not in text
        assert _render_backend(text, 'rocksdb') == before


def test_backend_from_values_renders_hashmap_without_rocksdb_options():
    """hashmap: no RocksDB option, no incremental checkpoints, always the
    checkpoint interval (HashMap takes full checkpoints only)."""
    for checkpointing in (False, True):
        text = _dump(utils.create_statementmap('shacl-validation', ['t'], ['v'], ['ns/cm'], checkpointing,
                                               backend_from_values=True))
        settings = _render_backend(text, 'hashmap')['spec']['sqlsettings']
        keys = [k for setting in settings for k in setting]
        assert {"state.backend": "hashmap"} in settings
        assert keys.count('execution.checkpointing.interval') == 1
        assert CHECKPOINT in settings
        assert not any('rocksdb' in k or k == 'state.backend.incremental' for k in keys)
        rocksdb = _render_backend(text, 'rocksdb')['spec']['sqlsettings']
        assert rocksdb[-len(ROCKSDB) - checkpointing:] == ROCKSDB + ([CHECKPOINT] if checkpointing else [])
        assert [k for s in rocksdb for k in s].count('execution.checkpointing.interval') == int(checkpointing)


def test_backend_from_values_block_is_a_helm_if_else():
    text = _dump(utils.create_statementmap('shacl-validation', [], [], ['ns/cm'], backend_from_values=True))
    tail = text.split('table.exec.source.idle-timeout')[1].split('sqlstatementmaps')[0]
    block = [line for line in tail.splitlines()[1:] if line.strip()]
    assert block[0] == '  {{- if eq (toString .Values.flink.stateBackend) "hashmap" }}'
    assert block[1] == '  - state.backend: hashmap'
    assert '  {{- else }}' in block
    assert block[-1] == '  {{- end }}'


def test_no_rocksdb_has_no_backend_block():
    """NOROCKSDB=true: no backend settings at all, as before."""
    for checkpointing in (False, True):
        statementset = utils.create_statementmap('shacl-validation', [], [], ['ns/cm'], checkpointing,
                                                 use_rocksdb=False, backend_from_values=True)
        text = _dump(statementset)
        assert '{{- if' not in text
        settings = statementset['spec']['sqlsettings']
        assert not any('state.backend' in s for s in settings)
        assert (CHECKPOINT in settings) == checkpointing


def test_statementset_parallelism_is_a_parameter():
    statementset = utils.create_statementmap('shacl-validation', [], [], ['ns/cm'],
                                             parallelism='{{ .Values.flink.validationParallelism }}')
    assert {"parallelism.default": "{{ .Values.flink.validationParallelism }}"} in statementset['spec']['sqlsettings']
    statementset = utils.create_statementmap('shacl-validation', [], [], ['ns/cm'])
    assert {"parallelism.default": "{{ .Values.flink.defaultParalellism }}"} in statementset['spec']['sqlsettings']


def test_dump_statementmap_without_marker_is_plain_yaml():
    statementset = utils.create_statementmap('rdf-statements', [], [], ['ns/cm'], use_rocksdb=False)
    assert ruamel.yaml.YAML(typ='safe').load(_dump(statementset)) == statementset


def test_create_configmap():
    result = utils.create_configmap('object', ['statementset1', 'statementset2'])
    assert result == {
        'apiVersion': 'v1',
        'kind': 'ConfigMap',
        'metadata': {
            'name': 'object'
        },
        'data': {
            0: 'statementset1',
            1: 'statementset2'
        }
    }


def test_create_kafka_topic():
    result = utils.create_kafka_topic('name', 'topic_name', ['kafka_topic_object_label',
                                      'label'], {'compression.type': 'lz4'})
    assert result == {
        'apiVersion': 'kafka.strimzi.io/v1beta2',
        'kind': 'KafkaTopic',
        'metadata': {
            'name': 'name',
            'labels': {
                'kafka_topic_object_label': 'label'
            }
        },
        'spec': {
            'partitions': 1,
            'replicas': 1,
            'config': {'compression.type': 'lz4'},
            'topicName': 'topic_name'
        }
    }


def test_create_kafka_topic_rolls_segments_at_the_retention():
    # Kafka deletes only closed segments: without segment.ms the open segment
    # of a busy topic lives for the broker default of 7 days.
    config = {'retention.ms': '{{.Values.retention}}'}
    result = utils.create_kafka_topic('name', 'topic', ['label', 'value'], config)
    assert result['spec']['config'] == {'retention.ms': '{{.Values.retention}}',
                                        'segment.ms': '{{ max 3600000 (int64 .Values.retention) }}'}
    # the caller's dict is shared between topics and must stay as it was
    assert config == {'retention.ms': '{{.Values.retention}}'}


def test_create_kafka_topic_keeps_an_explicit_segment_ms():
    config = {'retention.ms': 3600000, 'segment.ms': 600000}
    result = utils.create_kafka_topic('name', 'topic', ['label', 'value'], config)
    assert result['spec']['config']['segment.ms'] == 600000


def test_segment_ms_is_the_retention_with_a_one_hour_floor():
    assert utils.segment_ms(86400000) == 86400000
    assert utils.segment_ms(3600000) == 3600000
    # a 10 s topic rolled at 10 s would lose records a restarted reader needs
    assert utils.segment_ms(10000) == 3600000
    assert utils.segment_ms('{{ .Values.a.b }}') == '{{ max 3600000 (int64 .Values.a.b) }}'
    # anything else is not guessed at
    assert utils.segment_ms('600000') == '600000'


def test_strip_class():
    result = utils.strip_class('https://testurl.com/path')
    assert result == 'path'
    result = utils.strip_class('https://testurl.com/path#realPath')
    assert result == 'realPath'


def test_create_output_folder(tmp_path):
    utils.create_output_folder(tmp_path)

    assert os.path.exists(tmp_path) is True
    try:
        utils.create_output_folder(tmp_path)
        assert True
    except FileExistsError:
        assert False


def test_wrap_ngsild_variable():
    ctx = {
        'bounds': {'var': 'TABLE.`id`'},
        'entity_variables': {},
        'time_variables': {},
        'property_variables': {rdflib.Variable('var'): True}
    }
    var = rdflib.Variable('var')
    bounds = utils.wrap_ngsild_variable(ctx, var)
    assert bounds == "'<' || TABLE.`id` || '>'"

    ctx = {
        'bounds': {'var': 'TABLE.`id`'},
        'entity_variables': {},
        'time_variables': {},
        'property_variables': {rdflib.Variable('var'): False}
    }
    var = rdflib.Variable('var')
    bounds = utils.wrap_ngsild_variable(ctx, var)
    assert bounds == '\'"\' || TABLE.`id` || \'"\''


def test_process_sql_dialect():
    expression = "SQL_DIALECT_STRIP_IRI{stripme}xxSQL_DIALECT_STRIP_LITERAL{literal}\
yySQL_DIALECT_TIME_TO_MILLISECONDS{time}\
zzSQL_DIALECT_CURRENT_TIMESTAMP, SQL_DIALECT_INSERT_ATTRIBUTES,SQL_DIALECT_SQLITE_TIMESTAMP, SQL_DIALECT_CAST"
    isSqlite = False
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == "REGEXP_REPLACE(CAST(stripme as STRING), '>|<', '')\
xxREGEXP_REPLACE(CAST(literal as STRING), '\\\"', '')\
yy1000 * UNIX_TIMESTAMP(REPLACE(REPLACE(TRY_CAST(time AS STRING), 'T', ' '), 'Z', '')) + \
EXTRACT(MILLISECOND FROM TRY_CAST(REPLACE(REPLACE(TRY_CAST(time AS STRING), 'T', ' '), 'Z', '') as TIMESTAMP))\
zzCURRENT_TIMESTAMP, INSERT into attributes_insert, TRY_CAST"

    isSqlite = True
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == 'ltrim(rtrim(stripme, \'>\'), \'<\')xxtrim(literal, \'\\"\')yyCAST(julianday(time) \
* 86400000 as INTEGER)zzdatetime(), INSERT OR REPLACE INTO attributes_insert_filter,CURRENT_TIMESTAMP, CAST'

    # Check recursive strutures

    isSqlite = False
    expression = "SQL_DIALECT_STRIP_IRI{SQL_DIALECT_STRIP_IRI{SQL_DIALECT_STRIP_IRI{stripme}}}"
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == "REGEXP_REPLACE(CAST(REGEXP_REPLACE(CAST(REGEXP_REPLACE(CAST(stripme as STRING), \
'>|<', '') as STRING), '>|<', '') as STRING), '>|<', '')"

    isSqlite = True
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == "ltrim(rtrim(ltrim(rtrim(ltrim(rtrim(stripme, '>'), '<'), '>'), '<'), '>'), '<')"

    isSqlite = False
    expression = "SQL_DIALECT_STRIP_LITERAL{SQL_DIALECT_TIME_TO_MILLISECONDS{SQL_DIALECT_STRIP_IRI{test}}}"
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == (
        "REGEXP_REPLACE(CAST(1000 * UNIX_TIMESTAMP(REPLACE(REPLACE(TRY_CAST("
        "REGEXP_REPLACE(CAST(test as STRING), '>|<', '') AS STRING), 'T', ' '), 'Z', '')) + "
        "EXTRACT(MILLISECOND FROM TRY_CAST(REPLACE(REPLACE(TRY_CAST("
        "REGEXP_REPLACE(CAST(test as STRING), '>|<', '') AS STRING), 'T', ' '), 'Z', '') "
        "as TIMESTAMP)) as STRING), '\\\"', '')")

    isSqlite = True
    result_expression = utils.process_sql_dialect(expression, isSqlite)
    assert result_expression == 'trim(CAST(julianday(ltrim(rtrim(test, \'>\'), \'<\')) * 86400000 as INTEGER), \'\\"\')'


def test_transitive_closure():
    # Define a custom namespace for testing
    TEST = Namespace("http://example.org/test#")

    # Create an RDF graph for testing
    g = Graph()
    g.bind("test", TEST)

    # Add some initial triples
    g.add((TEST.A, RDF.type, RDFS.Class))
    g.add((TEST.B, RDF.type, RDFS.Class))
    g.add((TEST.A, RDFS.subClassOf, TEST.B))

    g.add((TEST.C, RDF.type, OWL.Class))
    g.add((TEST.C, RDFS.subClassOf, TEST.A))

    # Add a transitive property
    g.add((TEST.transitiveProp, RDF.type, OWL.TransitiveProperty))
    g.add((TEST.X, TEST.transitiveProp, TEST.Y))
    g.add((TEST.Y, TEST.transitiveProp, TEST.Z))

    # Add a container type
    g.add((TEST.container, RDF.type, RDF.Bag))
    g.add((TEST.container, RDF._1, Literal("value1")))
    g.add((TEST.container, RDF._2, Literal("value2")))

    # Apply the transitive_closure function to the graph
    closure_graph = utils.transitive_closure(g)
    for s, p, o in closure_graph:
        print((s, p, o))
    # Check if the reflexive relationships are added
    assert (TEST.A, RDFS.subClassOf, TEST.A) in closure_graph
    assert (TEST.B, RDFS.subClassOf, TEST.B) in closure_graph
    assert (TEST.C, RDFS.subClassOf, TEST.C) in closure_graph

    # Check if the transitive relationships are added
    assert (TEST.A, RDFS.subClassOf, TEST.B) in closure_graph
    assert (TEST.C, RDFS.subClassOf, TEST.B) in closure_graph

    # Check transitive property propagation
    assert (TEST.X, TEST.transitiveProp, TEST.Z) in closure_graph

    # Check container relationships
    assert (TEST.container, RDF.type, RDFS.Container) in closure_graph
    assert (TEST.container, RDFS.member, Literal("value1", datatype=XSD.string)) in closure_graph
    assert (TEST.container, RDFS.member, Literal("value2", datatype=XSD.string)) in closure_graph


def test_rdf_list_to_pylist():
    # Define a custom namespace for testing
    TEST = Namespace("http://example.org/test#")

    # Create an RDF graph for testing
    g = Graph()
    g.bind("test", TEST)

    # Test empty list
    empty_list = BNode()
    g.add((empty_list, RDF.first, RDF.nil))
    result = utils.rdf_list_to_pylist(g, RDF.nil)
    assert result == []

    # Test flat list
    flat_list = BNode()
    g.add((flat_list, RDF.first, Literal("item1")))
    g.add((flat_list, RDF.rest, BNode()))
    g.add((flat_list, RDF.rest, RDF.nil))
    result = utils.rdf_list_to_pylist(g, flat_list)
    assert result == ["item1"]

    # Test nested list
    nested_list = BNode()
    inner_list = BNode()
    g.add((nested_list, RDF.first, inner_list))
    g.add((nested_list, RDF.rest, RDF.nil))
    g.add((inner_list, RDF.first, Literal("nested_item")))
    g.add((inner_list, RDF.rest, RDF.nil))
    result = utils.rdf_list_to_pylist(g, nested_list)
    assert result == [["nested_item"]]

    # Test list with URIRef
    uri_list = BNode()
    g.add((uri_list, RDF.first, TEST.item))
    g.add((uri_list, RDF.rest, RDF.nil))
    result = utils.rdf_list_to_pylist(g, uri_list)
    assert result == [str(TEST.item)]

    # Test invalid head type
    result = utils.rdf_list_to_pylist(g, Literal("invalid"))
    assert result == Literal("invalid")


def test_split_statementsets():
    # Test case 1: Simple split
    statementsets = ["short", "mediumlength", "longstatement"]
    max_map_size = 10
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == [["short"], ["mediumlength"], ["longstatement"]]

    # Test case 2: Grouping strings
    statementsets = ["short", "medium", "long"]
    max_map_size = 14
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == [["short", "medium"], ["long"]]

    # Test case 3: All strings fit in one group
    statementsets = ["short", "medium", "long"]
    max_map_size = 50
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == [["short", "medium", "long"]]

    # Test case 4: Empty input
    statementsets = []
    max_map_size = 10
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == []

    # Test case 5: Single string larger than max_map_size
    statementsets = ["verylongstatement"]
    max_map_size = 10
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == [["verylongstatement"]]

    # Test case 6: Strings with exact fit
    statementsets = ["short", "medium"]
    max_map_size = len("short") + len("medium")
    result = utils.split_statementsets(statementsets, max_map_size)
    assert result == [["short", "medium"]]


def test_add_table_values():
    # Test case 1: Basic SQL dialect (SQLITE)
    values = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]
    table = [{"id": "INTEGER"}, {"name": "STRING"}]
    sqldialect = utils.SQL_DIALECT.SQLITE
    table_name = "test_table"
    result = utils.add_table_values(values, table, sqldialect, table_name)
    expected = [
        "INSERT OR REPLACE INTO test_table VALUES"
        "(1,'Alice'),"
        " (2,'Bob');"
    ]
    assert result == expected

    # Test case 2: Basic SQL dialect (SQL)
    sqldialect = utils.SQL_DIALECT.SQL
    result = utils.add_table_values(values, table, sqldialect, table_name)
    expected = [
        "INSERT INTO test_table VALUES"
        "(1,'Alice'),"
        " (2,'Bob');"
    ]
    assert result == expected

    # Test case 3: Null values
    values = [{"id": None, "name": "Alice"}, {"id": 2, "name": None}]
    result = utils.add_table_values(values, table, sqldialect, table_name)
    expected = [
        "INSERT INTO test_table VALUES"
        "(CAST (NULL as INTEGER),'Alice'),"
        " (2,CAST (NULL as STRING));"
    ]
    assert result == expected

    # Test case 4: Empty values
    values = []
    result = utils.add_table_values(values, table, sqldialect, table_name)
    expected = []
    assert result == expected

    def test_create_statementmap_use_rocksdb_and_checkpointing():
        # Test with use_rocksdb=True and enable_checkpointing=True
        result = utils.create_statementmap(
            'object', 'table_object', 'view', ['namespace/configmap'],
            enable_checkpointing=True, use_rocksdb=True
        )
        sqlsettings = result['spec']['sqlsettings']
        assert any("state.backend" in s for s in sqlsettings)
        assert any("execution.checkpointing.interval" in s for s in sqlsettings)

        # Test with use_rocksdb=False and enable_checkpointing=True
        result = utils.create_statementmap(
            'object', 'table_object', 'view', ['namespace/configmap'],
            enable_checkpointing=True, use_rocksdb=False
        )
        sqlsettings = result['spec']['sqlsettings']
        assert not any("state.backend" in s for s in sqlsettings)
        assert any("execution.checkpointing.interval" in s for s in sqlsettings)

        # Test with use_rocksdb=True and enable_checkpointing=False
        result = utils.create_statementmap(
            'object', 'table_object', 'view', ['namespace/configmap'],
            enable_checkpointing=False, use_rocksdb=True
        )
        sqlsettings = result['spec']['sqlsettings']
        assert any("state.backend" in s for s in sqlsettings)
        assert not any("execution.checkpointing.interval" in s for s in sqlsettings)

        # Test with use_rocksdb=False and enable_checkpointing=False
        result = utils.create_statementmap(
            'object', 'table_object', 'view', ['namespace/configmap'],
            enable_checkpointing=False, use_rocksdb=False
        )
        sqlsettings = result['spec']['sqlsettings']
        assert not any("state.backend" in s for s in sqlsettings)
        assert not any("execution.checkpointing.interval" in s for s in sqlsettings)


def test_iso_timestamp_dialect():
    expression = "SQL_DIALECT_ISO_TIMESTAMP{ts}"
    sqlite = utils.process_sql_dialect(expression, True)
    assert sqlite == "(strftime('%Y-%m-%dT%H:%M:%f', ts) || 'Z')"
    flink = utils.process_sql_dialect(expression, False)
    assert flink == (
        "(DATE_FORMAT(TRY_CAST(REPLACE(REPLACE(TRY_CAST(ts AS STRING), 'T', ' '), 'Z', '') "
        "AS TIMESTAMP), 'yyyy-MM-dd''T''HH:mm:ss.') || "
        "LPAD(CAST(EXTRACT(MILLISECOND FROM TRY_CAST(REPLACE(REPLACE(TRY_CAST(ts AS STRING), "
        "'T', ' '), 'Z', '') AS TIMESTAMP)) AS STRING), 3, '0') || 'Z')"
    )


def test_wrap_time_variable_serializes_iso():
    var = rdflib.Variable('ts')
    ctx = {
        'bounds': {'ts': 'TABLE.`observedAt`'},
        'property_variables': {},
        'entity_variables': {},
        'time_variables': {var: True},
        'query': 'test',
    }
    result = utils.wrap_ngsild_variable(ctx, var)
    assert result == "'\"' || SQL_DIALECT_ISO_TIMESTAMP{TABLE.`observedAt`} || '\"'"


def test_format_node_type_writes_every_literal_in_its_lexical_form():
    """OPC UA knowledge carries xsd:boolean, xsd:int and xsd:dateTime literals;
    toPython() turned them into bool, int and datetime, and formatting crashed
    (openspec gh-944-opcua-kms-package)."""
    assert utils.format_node_type(Literal(True)) == '\'"true"\''
    moment = Literal('2026-11-10T10:00:00Z', datatype=XSD.dateTime)
    assert utils.format_node_type(moment) == f'\'"{moment}"\''   # rdflib's lexical form
    assert utils.format_node_type(Literal("it's")) == '\'"it\'\'s"\''
    assert utils.format_node_type(Literal('1.5', datatype=XSD.decimal)) == "'1.5'"


def test_format_node_type_writes_an_xsd_int_as_a_number_like_an_xsd_integer():
    """xsd:int is a number, as xsd:integer is: OPC UA knowledge typed xsd:int
    must not become the string '"5"' (#947)."""
    assert utils.format_node_type(Literal('5', datatype=XSD.int)) == "'5'"
    assert utils.format_node_type(Literal('-7', datatype=XSD.int)) == "'-7'"
    assert utils.format_node_type(Literal('5', datatype=XSD.integer)) == "'5'"
    # Its kin, as the SPARQL compilers treat them: OPC UA's UInt32 is xsd:unsignedInt.
    for datatype in (XSD.long, XSD.short, XSD.byte, XSD.unsignedInt, XSD.unsignedLong,
                     XSD.unsignedShort, XSD.unsignedByte, XSD.nonNegativeInteger):
        assert utils.format_node_type(Literal('5', datatype=datatype)) == "'5'", datatype
    assert set(utils.NUMERIC_DATATYPES) >= set(sparql_to_sql.NUMERIC) | set(sparql_ladder.NUMERIC)


def test_format_node_type_writes_a_language_tagged_literal_as_its_text():
    """A language-tagged literal is written as its lexical form, quoted; the
    tag is not part of the value (#947)."""
    assert utils.format_node_type(Literal('Pumpe', lang='de')) == '\'"Pumpe"\''
    assert utils.format_node_type(Literal("l'eau", lang='fr')) == '\'"l\'\'eau"\''


# --- load_graph and with_canonical_blank_nodes ----------------------------------

KNOWLEDGE_TTL = '''@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:A rdfs:subClassOf [ a owl:Restriction ; owl:onProperty ex:p ; owl:someValuesFrom ex:B ] .
ex:B rdfs:label "B", "B"@en ; ex:n 1 ; ex:list ( 1 "two" ex:three ) .
_:x ex:p _:y . _:y ex:p "y" .
'''


def _ttl(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def _ground(graph):
    return {t for t in graph if not any(isinstance(x, BNode) for x in t)}


def test_load_graph_holds_what_rdflibs_parser_reads_into_an_oxigraph_store(tmp_path):
    path = _ttl(tmp_path, 'k.ttl', KNOWLEDGE_TTL)
    reference = Graph(store="Oxigraph")
    reference.parse(path)
    loaded = utils.load_graph(path)
    assert len(loaded) == len(reference)
    assert _ground(loaded) == _ground(reference)


def test_load_graph_keeps_the_blank_nodes_of_two_files_apart(tmp_path):
    a = _ttl(tmp_path, 'a.ttl', '_:b0 <http://ex/p> "A" .\n')
    b = _ttl(tmp_path, 'b.ttl', '_:b0 <http://ex/p> "B" .\n')
    loaded = utils.load_graph(a, b)
    assert len({s for s, _, _ in loaded}) == 2


def test_load_graph_falls_back_to_rdflib_for_what_oxigraph_rejects(tmp_path):
    """A file Oxigraph's parser refuses is read again, from scratch, by rdflib's;
    triples it had already added are not kept."""
    path = _ttl(tmp_path, 'k.ttl', KNOWLEDGE_TTL)
    real_parse = Graph.parse

    def strict(graph, source=None, format=None, **kwargs):
        if format and format.startswith('ox-'):
            graph.add((rdflib.URIRef('http://ex/partial'), RDF.type, RDFS.Class))
            raise SyntaxError('refused')
        return real_parse(graph, source, format=format, **kwargs)

    with patch.object(Graph, 'parse', strict):
        loaded = utils.load_graph(path)
    reference = Graph(store="Oxigraph")
    reference.parse(path)
    assert len(loaded) == len(reference) and _ground(loaded) == _ground(reference)


def test_canonical_blank_nodes_do_not_depend_on_the_parse(tmp_path):
    path = _ttl(tmp_path, 'k.ttl', KNOWLEDGE_TTL)
    prefixes = [line for line in KNOWLEDGE_TTL.splitlines() if line.startswith('@prefix')]
    statements = [line for line in KNOWLEDGE_TTL.splitlines() if line and not line.startswith('@prefix')]
    reordered = _ttl(tmp_path, 'r.ttl', '\n'.join(prefixes + statements[::-1]) + '\n')
    first = utils.with_canonical_blank_nodes(utils.load_graph(path))
    second = utils.with_canonical_blank_nodes(utils.load_graph(path))
    third = utils.with_canonical_blank_nodes(utils.load_graph(reordered))
    assert sorted(map(str, first)) == sorted(map(str, second)) == sorted(map(str, third))
    original = utils.load_graph(path)
    assert len(first) == len(original) and _ground(first) == _ground(original)


def test_sources_never_go_idle_under_mini_batch():
    """Mini-batch without an event-time operator flushes its bundles on the
    processing-time watermarks of an assigner after every source, and Flink
    drops those while the source is idle. An idle-timeout made the entities
    and attributes sources idle one timeout after their last record, so a
    bundle fed by them alone -- a node check's focus GROUP BY -- held its rows
    until the next write or checkpoint (the e2e node-shape alert stayed open
    for ~180 s). Every statementset with mini-batch on disables idleness, and
    no helm value can turn it back on."""
    for kwargs in ({}, {'backend_from_values': True}, {'use_rocksdb': False}, {'enable_checkpointing': True}):
        settings = utils.create_statementmap('shacl-validation', [], [], ['ns/cm'], **kwargs)['spec']['sqlsettings']
        flat = {k: v for setting in settings for k, v in setting.items()}
        assert flat['table.exec.mini-batch.enabled'] == 'true'
        assert flat['table.exec.source.idle-timeout'] == '0 ms'


def test_cdc_sources_keep_their_mini_batch_assigner():
    """With digest reuse a postgres-cdc source read by every statement with
    nothing shared above it is an optimize block whose root is the bare scan,
    and Flink 1.20's MiniBatchIntervalInferRule puts no assigner above it. The
    constraint tables then emit no watermark, every join with them forwards
    Long.MIN_VALUE, and mini-batch bundles after it flush only at checkpoints
    (the e2e node-shape alert came 1-3 min late, one checkpoint per pass
    through the trigger topic). cdc-events-duplicate puts a shared
    ChangelogNormalize above the CDC scans, so the assigner comes back. It
    must be set wherever mini-batch and digest reuse are both on."""
    for kwargs in ({}, {'backend_from_values': True}, {'use_rocksdb': False}, {'enable_checkpointing': True}):
        settings = utils.create_statementmap('shacl-validation', [], [], ['ns/cm'], **kwargs)['spec']['sqlsettings']
        flat = {k: v for setting in settings for k, v in setting.items()}
        assert flat['table.exec.mini-batch.enabled'] == 'true'
        assert flat['table.optimizer.reuse-optimize-block-with-digest-enabled'] == 'true'
        assert flat['table.exec.source.cdc-events-duplicate'] == 'true'
