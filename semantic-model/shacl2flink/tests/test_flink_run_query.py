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
"""The run check of the Build (make test-flink-plan, #1257): run_query.py
runs one constraint on a fixed scenario in Flink and compares the answer with
SQLite's. Flink itself runs only in make test-flink-plan."""

import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'flink_plan'))
import run_query  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCENARIO = os.path.join(HERE, 'flink_plan', 'state-value-not-exists.json')
E = 'https://industryfusion.github.io/contexts/example/v0/base_entities/'
SUB_CLASS_OF = '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'

# sql-client's tableau output of a settled streaming query
TABLEAU = '''+----+------------------+
| op |             this |
+----+------------------+
| +I |     urn:filter:1 |
| +I |     urn:cutter:2 |
| -D |     urn:cutter:2 |
| +I |     urn:filter:2 |
| -U |     urn:filter:2 |
| +U |     urn:filter:2 |
+----+------------------+
Received a total of 6 rows (4.27 seconds)
'''


@pytest.fixture(scope='module')
def compiled():
    scenario = run_query.load(SCENARIO)
    sql, closed = run_query.compile_query(scenario)
    return scenario, sql, run_query.rows(scenario, closed)


def test_the_scenario_reads_its_files_next_to_it():
    scenario = run_query.load(SCENARIO)
    assert os.path.isfile(scenario['shacl']) and os.path.isfile(scenario['knowledge'])
    assert scenario['shape'] == 'StateValueShape'


def test_the_shape_is_named_by_the_end_of_its_iri(tmp_path):
    scenario = run_query.load(SCENARIO)
    with pytest.raises(SystemExit, match='NoSuchShape: 0 sh:sparql shapes'):
        run_query.compile_query(dict(scenario, shape='NoSuchShape'))


def test_the_knowledge_is_read_as_it_is_loaded_closed(compiled):
    _, sql, tables = compiled
    assert 'NOT EXISTS' in sql
    # every class is its own subclass and Plasmacutter a Machine, through Cutter
    assert (f'<{E}Cutter>', SUB_CLASS_OF, f'<{E}Cutter>') in tables['rdf']
    assert (f'<{E}Plasmacutter>', SUB_CLASS_OF, f'<{E}Machine>') in tables['rdf']


def test_an_entity_without_properties_has_no_attribute_rows(compiled):
    scenario, _, tables = compiled
    assert ('urn:filter:3', f'{E}Filter', None) in tables['entities_view']
    assert not [row for row in tables['attributes_view'] if row[1] == 'urn:filter:3']
    assert len(tables['attributes_view']) == len([e for e in scenario['entities'] if e.get('properties')])


def test_sqlite_reports_what_the_scenario_expects(compiled):
    scenario, sql, tables = compiled
    assert run_query.in_sqlite(sql, tables) == sorted(scenario['violations'])


def test_the_script_reads_the_csv_files_and_selects_the_focus_nodes(compiled, tmp_path):
    _, sql, tables = compiled
    run_query.script(sql, tables, str(tmp_path))
    query = (tmp_path / 'query.sql').read_text()
    assert "'execution.runtime-mode' = 'streaming'" in query
    for name in tables:
        assert f"CREATE TABLE {name} (" in query and f"'path' = '/query/{name}'" in query
        assert (tmp_path / name / 'data.csv').exists()
    assert '`deleted` BOOLEAN' in query
    assert query.rstrip().endswith(');') and 'SELECT DISTINCT `this` FROM (' in query
    assert 'SQL_DIALECT' not in query
    # a NULL is an empty field, read back as NULL
    assert (tmp_path / 'entities_view' / 'data.csv').read_text().splitlines()[0].endswith(',')
    assert 'start-cluster.sh' in (tmp_path / 'run.sh').read_text()


def test_the_changelog_keeps_what_was_not_retracted():
    assert run_query.net(TABLEAU) == ['urn:filter:1', 'urn:filter:2']


def test_a_flink_error_or_no_result_stops_the_check():
    with pytest.raises(SystemExit, match='could not run the query'):
        run_query.net('[ERROR] Could not execute SQL statement. Reason:\norg.apache.flink...')
    with pytest.raises(SystemExit, match='no result'):
        run_query.net('Flink SQL> ')


def fake_docker(monkeypatch, output, code=0):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, code, stdout=output)
    monkeypatch.setattr(run_query.subprocess, 'run', run)
    return calls


def tableau(*kept):
    rows = ''.join(f'| +I | {value} |\n' for value in kept)
    return f'| op | this |\n{rows}Received a total of {len(kept)} rows\n'


def test_the_command_passes_when_flink_and_sqlite_agree(tmp_path, monkeypatch, capsys):
    calls = fake_docker(monkeypatch, tableau('urn:filter:1', 'urn:cutter:1', 'urn:plasmacutter:2'))
    run_query.main([SCENARIO, '--image', 'plan:test', '--workdir', str(tmp_path / 'run')])
    assert calls == [['docker', 'run', '--rm', '-v', f'{tmp_path / "run"}:/query:ro', 'plan:test',
                      'bash', '/query/run.sh']]
    assert 'Flink and SQLite report' in capsys.readouterr().out


def test_the_command_fails_when_flink_keeps_something_else(monkeypatch):
    fake_docker(monkeypatch, tableau())
    with pytest.raises(SystemExit, match=r"Flink keeps \[\], SQLite and the scenario \['urn:cutter:1'"):
        run_query.main([SCENARIO, '--image', 'plan:test'])


def test_the_command_fails_when_sqlite_disagrees_with_the_scenario(tmp_path, monkeypatch):
    scenario = json.load(open(SCENARIO))
    scenario['violations'] = ['urn:filter:2']
    for key in ('shacl', 'knowledge'):
        scenario[key] = os.path.join(os.path.dirname(SCENARIO), scenario[key])
    (tmp_path / 's.json').write_text(json.dumps(scenario))
    calls = fake_docker(monkeypatch, tableau())
    with pytest.raises(SystemExit, match="SQLite reports .* the scenario expects \\['urn:filter:2'\\]"):
        run_query.main([str(tmp_path / 's.json')])
    assert calls == []


def test_docker_failing_by_itself_stops_the_check(monkeypatch):
    fake_docker(monkeypatch, 'Unable to find image', code=125)
    with pytest.raises(SystemExit, match='ended with 125'):
        run_query.main([SCENARIO, '--image', 'plan:test'])


def test_the_make_target_runs_the_scenario():
    with open(os.path.join(HERE, '..', 'Makefile')) as handle:
        makefile = handle.read()
    target = makefile[makefile.index('\ntest-flink-plan:'):]
    target = target[:target.index('\n\n\n')]
    assert 'tests/flink_plan/run_query.py tests/flink_plan/state-value-not-exists.json' in target
