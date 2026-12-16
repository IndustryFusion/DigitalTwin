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
"""The plan check of the Build (make test-flink-plan, #1236, #1271): the
script plan_sql.py writes and the verdict run_plan.py reads from sql-client.
Flink itself runs only in make test-flink-plan."""

import json
import os
import sys

import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'flink_plan'))
import plan_sql  # noqa: E402
import run_plan  # noqa: E402

TABLE = {
    'apiVersion': 'industry-fusion.com/v1alpha2', 'kind': 'BeamSqlTable',
    'metadata': {'name': 'attributes'},
    'spec': {'name': 'attributes', 'connector': 'kafka',
             'fields': [{'id': 'STRING'}, {'ts': 'TIMESTAMP(3) METADATA FROM \'timestamp\''}],
             'kafka': {'topic': 'iff.ngsild.attributes', 'properties': {'bootstrap.servers': 'kafka:9092'},
                       'scan.startup.mode': 'latest-offset'},
             'value': {'format': 'json'}}}
VIEW = {
    'apiVersion': 'industry-fusion.com/v1alpha1', 'kind': 'BeamSqlView',
    'metadata': {'name': 'attributes-view'},
    'spec': {'name': 'attributes_view',
             'sqlstatement': 'SELECT id FROM (\n  -- the newest first;\n  SELECT id FROM `attributes`)\n'
                             '  WHERE true;\n'}}
CONFIGMAP = {
    'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'validation-maps'},
    'data': {'0': 'INSERT INTO alerts SELECT id FROM attributes_view;',
             '1': '-- a comment line;\nINSERT INTO alerts SELECT id FROM attributes_view\n'}}


def statementset(settings=None, tables=('attributes',), views=('attributes-view',)):
    return {'apiVersion': 'industry-fusion.com/v1alpha4', 'kind': 'BeamSqlStatementSet',
            'metadata': {'name': 'shacl-validation'},
            'spec': {'tables': list(tables), 'views': list(views),
                     'sqlsettings': settings if settings is not None else [{'state.backend': 'hashmap'}],
                     'sqlstatementmaps': ['iff/validation-maps']}}


def render(tmp_path, *documents):
    path = tmp_path / 'render.yaml'
    path.write_text(yaml.safe_dump_all(documents))
    return str(path)


def statements_of(tmp_path, *documents):
    return plan_sql.plan_statements(plan_sql.load([render(tmp_path, *documents)]), 'shacl-validation')


def test_the_script_holds_what_the_job_runs_in_its_order(tmp_path):
    statements = statements_of(tmp_path, statementset(), TABLE, VIEW, CONFIGMAP)
    labels = [label for label, _ in statements]
    assert labels == ['the function sparql_route', 'the function sparql_step', 'the function sparql_match',
                      'the function sparql_value',
                      'the function sparql_text', 'the function sparql_group',
                      'the setting pipeline.name', 'the setting state.backend',
                      'the table attributes', 'the view attributes-view',
                      'statement 0 of the ConfigMap validation-maps', 'statement 1 of the ConfigMap validation-maps',
                      'the statement set, planned as one job']
    sql = dict(statements)
    assert sql['the setting pipeline.name'] == "SET 'pipeline.name' = 'iff/shacl-validation'"
    assert sql['the table attributes'].startswith('CREATE TABLE `attributes`')
    assert sql['statement 0 of the ConfigMap validation-maps'] == \
        'EXPLAIN INSERT INTO alerts SELECT id FROM attributes_view'
    assert sql['the statement set, planned as one job'] == (
        'EXPLAIN STATEMENT SET BEGIN\n'
        'INSERT INTO alerts SELECT id FROM attributes_view;\n'
        'INSERT INTO alerts SELECT id FROM attributes_view;\n'
        'END')


def test_comment_lines_and_the_final_semicolons_leave_the_statements(tmp_path):
    # sql-client -f ends a statement at a ';' at a line's end, in a comment
    # too; the view ends in ';' and the operator adds another one
    sql = dict(statements_of(tmp_path, statementset(), TABLE, VIEW, CONFIGMAP))
    view = sql['the view attributes-view']
    assert '--' not in view
    assert view.endswith('WHERE true')
    script = plan_sql.plan_script(statements_of(tmp_path, statementset(), TABLE, VIEW, CONFIGMAP))
    assert script.count(';\n') == len(statements_of(tmp_path, statementset(), TABLE, VIEW, CONFIGMAP)) + 2


def test_a_semicolon_ending_a_line_inside_a_statement_is_refused(tmp_path):
    configmap = dict(CONFIGMAP, data={'0': "INSERT INTO alerts SELECT 'a;\n' FROM attributes_view"})
    with pytest.raises(SystemExit, match='would split there'):
        statements_of(tmp_path, statementset(), TABLE, VIEW, configmap)


@pytest.mark.parametrize('key', ['state.backend', 'state.backend.type'])
def test_a_state_backend_flink_does_not_know_is_refused(tmp_path, key):
    # SET and EXPLAIN take any name; the job would fail only when it starts
    with pytest.raises(SystemExit, match='hashmapx, which Flink does not know'):
        statements_of(tmp_path, statementset([{key: 'hashmapx'}]), TABLE, VIEW, CONFIGMAP)


@pytest.mark.parametrize('backend', plan_sql.STATE_BACKENDS)
def test_the_state_backends_of_both_environments_pass(tmp_path, backend):
    sql = dict(statements_of(tmp_path, statementset([{'state.backend': backend}]), TABLE, VIEW, CONFIGMAP))
    assert sql['the setting state.backend'] == f"SET 'state.backend' = '{backend}'"


def test_a_setting_helm_did_not_render_is_refused(tmp_path):
    settings = [{'parallelism.default': '{{ .Values.flink.validationParallelism }}'}]
    with pytest.raises(SystemExit, match='not rendered'):
        statements_of(tmp_path, statementset(settings), TABLE, VIEW, CONFIGMAP)


@pytest.mark.parametrize('documents, message', [
    ((TABLE, VIEW, CONFIGMAP), 'no BeamSqlStatementSet'),
    ((statementset(tables=('attributes', 'entities')), TABLE, VIEW, CONFIGMAP), 'table entities'),
    ((statementset(views=('entities-view',)), TABLE, VIEW, CONFIGMAP), 'view entities-view'),
    ((statementset(), TABLE, VIEW), 'ConfigMap validation-maps'),
    ((statementset(), TABLE, VIEW, dict(CONFIGMAP, data={})), 'holds no statement'),
])
def test_what_the_releases_do_not_render_is_named(tmp_path, documents, message):
    with pytest.raises(SystemExit, match=message):
        statements_of(tmp_path, *documents)


def test_a_table_the_operator_cannot_create_is_named(tmp_path):
    table = {**TABLE, 'spec': {**TABLE['spec'], 'connector': 'filesystem'}}
    with pytest.raises(SystemExit, match='the table attributes: .*not supported connector'):
        statements_of(tmp_path, statementset(), table, VIEW, CONFIGMAP)


def test_the_command_writes_the_script_and_its_statements(tmp_path, capsys):
    release = render(tmp_path, statementset(), TABLE, VIEW, CONFIGMAP)
    output = str(tmp_path / 'plan.sql')
    plan_sql.main([release, '-o', output])
    listed = json.loads(open(output + '.json').read())
    assert len(listed) == 13
    assert open(output).read() == ''.join(item['sql'] + ';\n' for item in listed)
    assert '3 plans of shacl-validation' in capsys.readouterr().out


STATEMENTS = [{'label': 'the setting a', 'sql': "SET 'a' = 'b'"},
              {'label': 'the table t', 'sql': 'CREATE TABLE t (id STRING)'},
              {'label': 'statement 0', 'sql': 'EXPLAIN INSERT INTO t SELECT 1 AS one'},
              {'label': 'the statement set, planned as one job', 'sql': 'EXPLAIN STATEMENT SET BEGIN\nEND'}]
SUCCEEDED = '\x1b[34;1m[INFO] Execute statement succeeded.\x1b[0m\n'
PLAN = '== Abstract Syntax Tree ==\nLogicalSink(table=[t])\n'
FAILED = ('Flink SQL> \x1b[31;1m[ERROR] Could not execute SQL statement. Reason:\n'
          'org.apache.flink.sql.parser.impl.ParseException: Encountered "one" at line 1, column 38.\n'
          'Was expecting one of:\n    <IDENTIFIER> ...\x1b[0m\n\nShutting down the session...\ndone.\n')


def test_every_statement_with_its_result_passes():
    result = run_plan.verdict('[INFO] Executing SQL from file.\n' + SUCCEEDED * 2 + PLAN * 2, STATEMENTS)
    assert result.ok
    assert result.report == 'Flink planned all 2 plans (4 statements)'


def test_a_failed_statement_is_named_with_the_planners_message():
    result = run_plan.verdict(SUCCEEDED * 2 + FAILED, STATEMENTS)
    assert not result.ok
    assert 'statement 0 (statement 3 of 4):\nEXPLAIN INSERT INTO t SELECT 1 AS one' in result.report
    assert result.message.startswith('org.apache.flink.sql.parser.impl.ParseException: Encountered "one"')
    assert result.message.endswith('<IDENTIFIER> ...')


def test_a_failure_after_the_last_statement_still_fails():
    result = run_plan.verdict(SUCCEEDED * 2 + PLAN * 2 + FAILED, STATEMENTS)
    assert not result.ok
    assert 'after the last one' in result.report


def test_missing_results_fail_without_an_error():
    # sql-client ends with 0 whatever happened: a run cut short must not pass
    result = run_plan.verdict(SUCCEEDED * 2 + PLAN, STATEMENTS)
    assert not result.ok
    assert '3 results for 4 statements' in result.report


def fake_docker(tmp_path, monkeypatch, output, code=0):
    """A docker on the PATH that prints output and ends with code."""
    (tmp_path / 'out.txt').write_text(output)
    docker = tmp_path / 'bin' / 'docker'
    docker.parent.mkdir()
    docker.write_text(f'#!/bin/sh\necho "$@" > {tmp_path}/args\ncat {tmp_path}/out.txt\nexit {code}\n')
    docker.chmod(0o755)
    monkeypatch.setenv('PATH', f'{docker.parent}:{os.environ["PATH"]}')
    script = tmp_path / 'plan.sql'
    script.write_text(''.join(s['sql'] + ';\n' for s in STATEMENTS))
    (tmp_path / 'plan.sql.json').write_text(json.dumps(STATEMENTS))
    return str(script)


def test_the_command_runs_sql_client_in_the_image_and_passes(tmp_path, monkeypatch, capsys):
    script = fake_docker(tmp_path, monkeypatch, SUCCEEDED * 2 + PLAN * 2)
    assert run_plan.main([script, '--image', 'plan:test']) == 0
    # a fixed heap: the machine's default was too little for the statement set at times (#1467)
    assert (tmp_path / 'args').read_text().split() == [
        'run', '--rm', '-e', 'JVM_ARGS=-Xmx8g', '-v', f'{tmp_path}:/plan:ro', 'plan:test',
        '/opt/flink/bin/sql-client.sh', '-f', '/plan/plan.sql']
    assert 'Flink planned all 2 plans' in capsys.readouterr().out


def test_the_command_fails_on_a_statement_flink_cannot_plan(tmp_path, monkeypatch, capsys):
    script = fake_docker(tmp_path, monkeypatch, SUCCEEDED * 2 + FAILED)
    assert run_plan.main([script, '--image', 'plan:test']) == 1
    assert 'The planner says:\norg.apache.flink' in capsys.readouterr().out


def test_an_expected_failure_passes_only_with_its_message(tmp_path, monkeypatch):
    script = fake_docker(tmp_path, monkeypatch, SUCCEEDED * 2 + FAILED)
    assert run_plan.main([script, '--image', 'plan:test', '--expect-failure', 'Encountered "one"']) == 0
    assert run_plan.main([script, '--image', 'plan:test', '--expect-failure', 'unexpected correlate']) == 1


def test_an_expected_failure_that_plans_fails(tmp_path, monkeypatch):
    script = fake_docker(tmp_path, monkeypatch, SUCCEEDED * 2 + PLAN * 2)
    assert run_plan.main([script, '--image', 'plan:test', '--expect-failure', 'Encountered "one"']) == 1


def test_docker_failing_by_itself_stops_the_check(tmp_path, monkeypatch):
    script = fake_docker(tmp_path, monkeypatch, 'Unable to find image', code=125)
    with pytest.raises(SystemExit, match='ended with 125'):
        run_plan.main([script, '--image', 'plan:test'])


def test_the_make_target_plans_both_engines_with_both_environments():
    with open(os.path.join(os.path.dirname(__file__), '..', 'Makefile')) as handle:
        makefile = handle.read()
    assert 'FLINK_PLAN_ENVIRONMENTS := default highthroughput' in makefile
    recipe = makefile.split('\ntest-flink-plan:', 1)[1].split('\n\n', 1)[0]
    assert 'for engine in classic ladder' in recipe
    # the ladder's build plans the whole e2e KMS, its fallback shapes on classic beside the ladder (#1401)
    assert 'without_shapes' not in recipe and 'dir=tests/e2e-kms;' in recipe
    assert 'for environment in $(FLINK_PLAN_ENVIRONMENTS)' in recipe
    assert "--expect-failure 'Encountered \"one\"'" in recipe


REPO = os.path.join(os.path.dirname(__file__), '..', '..', '..')


def dockerfile_stages():
    """The stages of FlinkSqlGateway/Dockerfile as (FROM line, its lines)."""
    stages = []
    with open(os.path.join(REPO, 'FlinkSqlGateway', 'Dockerfile')) as handle:
        for line in handle:
            if line.startswith('FROM '):
                stages.append((line.strip(), []))
            elif stages:
                stages[-1][1].append(line)
    return stages


def test_the_gateway_image_stays_the_last_stage_of_its_dockerfile():
    # docker build without --target, and docker compose build, build the
    # last stage: the plan stage must not take the gateway image's place
    stages = dockerfile_stages()
    last, body = stages[-1]
    assert last == 'FROM flink'
    assert any('gateway.js' in line for line in body)
    assert any('submitjob' in line for line in body)
    names = [line.split()[-1] for line, _ in stages[:-1]]
    assert 'plan' in names
    with open(os.path.join(REPO, 'docker-compose.yml')) as handle:
        build = yaml.safe_load(handle)['services']['flink-sql-gateway']['build']
    assert build == {'context': './FlinkSqlGateway'}


def test_the_plan_stage_holds_no_gateway():
    stages = dict(dockerfile_stages())
    body = ''.join(stages['FROM flink AS plan'])
    assert 'sparql-udf.jar' in body and 'flink-sql-connector-kafka 3.3.0-1.20' in body
    assert 'gateway' not in body.replace('the gateway, Node.js', '')
