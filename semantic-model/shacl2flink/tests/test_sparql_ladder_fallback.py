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
SPARQL_ENGINE=ladder (alpha) falls back to classic per shape (openspec
shacl2flink/sparql-compilation, "A shape the ladder refuses falls back to
classic", "The ladder's coverage is reported"): whole builds of
create_sql_checks_from_shacl.py on the data of tests/test_sparql_semantics.py.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import create_sql_checks_from_shacl as build
from lib import sparql_ladder
import test_sparql_semantics as semantics
from test_sparql_ladder_semantics import build_platform

ROOT = Path(__file__).resolve().parent.parent

# The ladder refuses these, classic compiles them (tests/test_sparql_ladder_semantics.py, LADDER_REFUSED).
VARIABLE_PREDICATE = '$this ?a [ ngsild:hasValue ?v ] . FILTER(?a IN (ex:speed, ex:limit) && ?v > 10)'
EXISTS = '$this ex:speed [ ngsild:hasValue ?v ] . FILTER EXISTS { $this ex:limit [ ngsild:hasValue ?l ] }'
# Both compile these.
FAST = '$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 10)'
ON = '$this ex:state [ ngsild:hasValue ex:on ]'
OFF = '$this ex:state [ ngsild:hasValue ex:off ]'
# Neither compiles it.
UNION = semantics.REFUSED['union'][0]


@pytest.fixture(scope='module')
def platform(tmp_path_factory):
    """The data of the semantics suite (tests/test_sparql_ladder_semantics.py)."""
    return build_platform(tmp_path_factory)


def sparql(where):
    escaped = f'{semantics.PREFIXES}SELECT $this WHERE {{ {where} }}'.replace('\\', '\\\\')
    return f'sh:sparql [ sh:message "found" ; sh:select """{escaped}""" ]'


def shape(name, *wheres, target='Machine'):
    return f'ex:{name} a sh:NodeShape ; sh:targetClass ex:{target} ; ' + ' ; '.join(sparql(w) for w in wheres) + ' .\n'


def compile_kms(root, name, shapes, engine, capsys):
    """Builds the shapes beside the semantics platform: (exit status, stderr, output folder)."""
    folder = root / name
    folder.mkdir()
    (folder / 'shacl.ttl').write_text(semantics.SHAPES + shapes)
    (folder / 'context.jsonld').write_text(json.dumps(semantics.CONTEXT))
    cwd = os.getcwd()
    os.chdir(folder)
    capsys.readouterr()
    try:
        build.main(str(folder / 'shacl.ttl'), str(root / 'knowledge.ttl'), str(folder / 'context.jsonld'), 'iff',
                   str(folder / 'output'), sparql_engine=engine)
        status = 0
    except SystemExit as exit:
        status = exit.code
    finally:
        os.chdir(cwd)
    return status, capsys.readouterr().err, folder / 'output'


def regexp(pattern, text):
    """SPARQL REGEX as the SQLite tests register it; the property checks of a whole build also pass NULL."""
    if pattern is None or text is None:
        return None
    return re.search(pattern, str(text)) is not None


def alerts(platform, output, ladder):
    """The SPARQL alerts of a build on the semantics data."""
    database = sqlite3.connect(':memory:')
    platform[2].backup(database)
    database.create_function('REGEXP', 2, regexp)
    if ladder:
        sparql_ladder.register_sqlite(database)
    database.executescript((output / 'shacl-validation.sqlite').read_text())
    return sorted(database.execute("SELECT resource, event, severity, `text` FROM alerts_bulk "
                                   "WHERE event LIKE 'SPARQLConstraintComponent%'").fetchall())


def coverage(output):
    return json.loads((output / 'sparql-coverage.json').read_text())


def test_a_variable_predicate_falls_back_and_the_rest_is_ladder(platform, capsys):
    """Scenario "A variable predicate"."""
    shapes = shape('AnyShape', VARIABLE_PREDICATE) + shape('FastShape', FAST)
    status, said, output = compile_kms(platform[0], 'variable-predicate', shapes, 'ladder', capsys)
    assert status == 0, said
    assert f'{semantics.EX}AnyShape' in said and 'the predicate' in said
    assert f'{semantics.EX}FastShape' not in said
    rows = (output / 'shacl-constraints.postgres').read_text()
    assert 'SPARQLConstraintComponent(FastShape)' in rows
    assert 'SPARQLConstraintComponent(AnyShape)' not in rows
    _, _, classic = compile_kms(platform[0], 'variable-predicate-classic', shapes, 'classic', capsys)
    found = alerts(platform, output, True)
    assert found == alerts(platform, classic, False)
    assert {event for _, event, severity, _ in found if severity != 'ok'} == {
        'SPARQLConstraintComponent(AnyShape)', 'SPARQLConstraintComponent(FastShape)'}


def test_every_refused_shape_is_named_in_one_build(platform, capsys):
    """Scenario "Two refused shapes"."""
    shapes = shape('AnyShape', VARIABLE_PREDICATE) + shape('ExistsShape', EXISTS) + \
        shape('FastShape', FAST)
    status, said, _ = compile_kms(platform[0], 'two-refused', shapes, 'ladder', capsys)
    assert status == 0, said
    lines = said.splitlines()
    assert any(f'{semantics.EX}AnyShape' in line and 'the predicate' in line for line in lines), said
    assert any(f'{semantics.EX}ExistsShape' in line and 'Builtin_EXISTS' in line for line in lines), said


def test_a_shape_with_one_refused_query_falls_back_whole(platform, capsys):
    """Scenario "One refused query of a shape"."""
    shapes = shape('MixedShape', FAST, VARIABLE_PREDICATE) + shape('OnShape', ON)
    status, said, output = compile_kms(platform[0], 'one-refused', shapes, 'ladder', capsys)
    assert status == 0, said
    rows = (output / 'shacl-constraints.postgres').read_text()
    assert 'SPARQLConstraintComponent(MixedShape)' not in rows
    assert 'SPARQLConstraintComponent(OnShape)' in rows
    _, _, classic = compile_kms(platform[0], 'one-refused-classic', shapes, 'classic', capsys)
    assert alerts(platform, output, True) == alerts(platform, classic, False)


def test_a_query_both_refuse_stops_the_build_with_classics_list(platform, capsys):
    """Scenario "Refused by both methods"."""
    shapes = shape('UnionShape', UNION) + shape('AnyShape', VARIABLE_PREDICATE) + shape('FastShape', FAST)
    status, said, _ = compile_kms(platform[0], 'union', shapes, 'ladder', capsys)
    assert status == 1
    assert 'SPARQL expression(s) cannot be compiled to Flink SQL' in said
    assert 'UnionShape' in said and 'UNION' in said


@pytest.mark.parametrize('name', sorted(name for name, (_, said) in semantics.REFUSED.items()
                                        if said == 'which the group does not bind'))
def test_a_bind_of_what_only_the_outside_binds_still_stops_the_build(platform, capsys, name):
    """Scenario "A BIND of what the group does not bind" (a regression guard: it holds on main too)."""
    shapes = shape('BindShape', semantics.REFUSED[name][0]) + shape('FastShape', FAST)
    status, said, _ = compile_kms(platform[0], re.sub(r'\W+', '-', f'bind-{name}'), shapes, 'ladder', capsys)
    assert status == 1
    assert 'BindShape' in said and 'BIND(' in said


def test_the_report_of_a_build_with_a_fallback(platform, capsys):
    """Scenario "A build with fallbacks": 3 of 4 queries, 3 of 4 shapes."""
    shapes = shape('AnyShape', VARIABLE_PREDICATE) + shape('FastShape', FAST) + shape('OnShape', ON) + \
        shape('OffShape', OFF)
    status, said, output = compile_kms(platform[0], 'report', shapes, 'ladder', capsys)
    assert status == 0, said
    assert 'SPARQL_ENGINE=ladder: 3 of 4 queries (75 %), 3 of 4 shapes' in said
    report = coverage(output)
    assert report['engine'] == 'ladder'
    assert report['queries'] == {'ladder': 3, 'all': 4}
    assert report['shapes'] == {'ladder': 3, 'all': 4}
    [fallback] = report['fallback']
    assert fallback['shape'] == f'{semantics.EX}AnyShape' and fallback['queries'] == 1
    assert any('the predicate' in reason for reason in fallback['reasons'])


def test_queries_and_shapes_are_counted_apart(platform, capsys):
    shapes = shape('MixedShape', FAST, VARIABLE_PREDICATE) + shape('OnShape', ON, OFF)
    status, said, output = compile_kms(platform[0], 'counted', shapes, 'ladder', capsys)
    assert status == 0, said
    report = coverage(output)
    assert report['queries'] == {'ladder': 2, 'all': 4}
    assert report['shapes'] == {'ladder': 1, 'all': 2}
    assert report['fallback'][0]['queries'] == 2


def test_the_report_of_a_build_without_a_fallback(platform, capsys):
    """Scenario "A build without fallbacks"."""
    status, said, output = compile_kms(platform[0], 'no-fallback', shape('FastShape', FAST) + shape('OnShape', ON),
                                       'ladder', capsys)
    assert status == 0, said
    assert 'SPARQL_ENGINE=ladder: 2 of 2 queries (100 %), 2 of 2 shapes' in said
    assert coverage(output) == {'engine': 'ladder', 'queries': {'ladder': 2, 'all': 2},
                                'shapes': {'ladder': 2, 'all': 2}, 'fallback': []}


def test_a_classic_build_reports_no_ladder(platform, capsys):
    status, said, output = compile_kms(platform[0], 'classic', shape('AnyShape', VARIABLE_PREDICATE) +
                                       shape('FastShape', FAST), 'classic', capsys)
    assert status == 0, said
    assert coverage(output) == {'engine': 'classic', 'queries': {'ladder': 0, 'all': 2},
                                'shapes': {'ladder': 0, 'all': 2}, 'fallback': []}


# The packages the ladder compiles completely (tests/test_sparql_ladder_parity.py, CASES; kms/example).
COMPLETE = [ROOT / 'tests' / 'sql-tests' / case for case in (
    'kms-constraints/test2', 'kms-constraints/test5', 'kms-constraints/test8', 'kms-constraints/test35',
    'kms-constraints/test38', 'kms-constraints/kms', 'kms-rules/test3', 'kms-rules/test4', 'kms-rules/test7',
    'kms-rules/test8')] + [ROOT.parent / 'kms' / 'example']


@pytest.mark.parametrize('folder', COMPLETE, ids=lambda folder: folder.name)
def test_nothing_refused_builds_as_before(folder, tmp_path, monkeypatch, capsys):
    """Scenario "Asked for, nothing refused": without a refused shape classic's SPARQL translations are not
    called, so the build is the ladder's and the properties' alone, as before the fallback (a regression
    guard; the byte comparison with main is in the Pull Request)."""
    def not_called(*args, **kwargs):
        raise AssertionError('classic compiled SPARQL in a build without a fallback')
    monkeypatch.setattr(build, 'translate_sparql', not_called)
    monkeypatch.setattr(build, 'translate_construct', not_called)
    monkeypatch.chdir(tmp_path)
    context = folder / 'context.jsonld'
    build.main(str(folder / 'shacl.ttl'), str(folder / 'knowledge.ttl'),
               str(context if context.exists() else COMPLETE[0] / 'context.jsonld'), 'iff', str(tmp_path / 'output'),
               sparql_engine='ladder')
    report = coverage(tmp_path / 'output')
    assert report['fallback'] == [] and report['queries']['ladder'] == report['queries']['all'] > 0
    assert (tmp_path / 'output' / 'sparql-ladder-joins.txt').exists()


# The shapes of tests/e2e-kms the ladder refuses, and why: the list shrinks as the ladder grows.
E2E_FALLBACK = {
    'E2EQueryAnyAttributeShape': 'the predicate',
    'E2EQueryListShape': 'the predicate',
    'E2EEURangeShape': 'sh:targetSubjectsOf',
}


def test_the_e2e_kms_falls_back_on_known_shapes_only(tmp_path):
    kms = ROOT / 'tests' / 'e2e-kms'
    subprocess.run([sys.executable, str(ROOT / 'create_sql_checks_from_shacl.py'), '--sparql-engine', 'ladder',
                    '-c', str(ROOT.parent / 'kms' / 'example' / 'context.jsonld'),
                    str(kms / 'shacl.ttl'), str(kms / 'knowledge.ttl')],
                   cwd=tmp_path, check=True, capture_output=True, env={**os.environ, 'PYTHONPATH': str(ROOT)})
    report = coverage(tmp_path / 'output')
    found = {entry['shape'].rsplit('/', 1)[-1]: ' '.join(entry['reasons']) for entry in report['fallback']}
    assert sorted(found) == sorted(E2E_FALLBACK)
    for name, reason in E2E_FALLBACK.items():
        assert reason in found[name], (name, found[name])
    assert report['queries']['all'] - report['queries']['ladder'] == sum(e['queries'] for e in report['fallback'])


def rule(name, where, target='Machine'):
    query = f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} WHERE {{ {where} }}'
    return f'ex:{name} a sh:NodeShape ; sh:targetClass ex:{target} ; ' \
        f'sh:rule [ a sh:SPARQLRule ; sh:construct """{query}""" ] .\n'


ATTRIBUTE_COLUMNS = 'id, parentId, entityId, name, nodeType, valueType, `type`, attributeValue, datasetId, unitCode, ' \
                    'lang, deleted, synced'


def alerts_after_the_rules(platform, output, ladder):
    """The alerts once the attributes the rules wrote are read back, as Kafka feeds them back on Flink."""
    script = (output / 'shacl-validation.sqlite').read_text()
    database = sqlite3.connect(':memory:')
    platform[2].backup(database)
    database.create_function('REGEXP', 2, regexp)
    if ladder:
        sparql_ladder.register_sqlite(database)
    database.executescript(script)
    written = database.execute(f'SELECT {ATTRIBUTE_COLUMNS} FROM attributes_insert_filter').fetchall()
    assert written, 'a rule that writes nothing proves nothing'
    again = sqlite3.connect(':memory:')
    platform[2].backup(again)
    again.create_function('REGEXP', 2, regexp)
    if ladder:
        sparql_ladder.register_sqlite(again)
    again.executemany(f'INSERT INTO attributes ({ATTRIBUTE_COLUMNS}) VALUES ({", ".join("?" * 13)})', written)
    again.executescript(script)
    return sorted(again.execute("SELECT resource, event, severity, `text` FROM alerts_bulk "
                                "WHERE event LIKE 'SPARQLConstraintComponent%'").fetchall())


@pytest.mark.parametrize('rules, constraint', [
    # a rule on classic (the ladder refuses its variable predicate) feeds a constraint on the ladder
    (rule('WriterShape', '$this ?a [ ngsild:hasValue ?v ] . FILTER(?a IN (ex:speed)) BIND(STR(?v) AS ?text)'),
     shape('ReaderShape', '$this ex:summary [ ngsild:hasValue ?s ]')),
    # a rule on the ladder feeds a constraint on classic
    (rule('WriterShape', '$this ex:speed [ ngsild:hasValue ?v ] . BIND(STR(?v) AS ?text)'),
     shape('ReaderShape', '$this ?a [ ngsild:hasValue ?s ] . FILTER(?a IN (ex:summary))')),
], ids=['classic rule, ladder constraint', 'ladder rule, classic constraint'])
def test_the_methods_meet_through_a_rule(platform, capsys, rules, constraint):
    name = re.sub(r'\W+', '-', rules[:60] + constraint[-40:])
    status, said, output = compile_kms(platform[0], f'meet-{name}', rules + constraint, 'ladder', capsys)
    assert status == 0, said
    assert len(coverage(output)['fallback']) == 1
    _, _, classic = compile_kms(platform[0], f'meet-classic-{name}', rules + constraint, 'classic', capsys)
    found = alerts_after_the_rules(platform, output, True)
    assert found == alerts_after_the_rules(platform, classic, False)
    assert any(severity != 'ok' for _, _, severity, _ in found)


def fallback_said(tmp_path, report):
    (tmp_path / 'sparql-coverage.json').write_text(json.dumps(report))
    return subprocess.run(['bash', '-c', f'set -euo pipefail; . ./validation_job.sh; OUTPUTDIR="{tmp_path}" '
                           'sparql_fallback'], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def test_the_deploy_names_the_fallbacks(tmp_path):
    """Scenario "The deploy names the fallbacks"."""
    said = fallback_said(tmp_path, {'engine': 'ladder', 'queries': {'ladder': 3, 'all': 4},
                                    'shapes': {'ladder': 3, 'all': 4},
                                    'fallback': [{'shape': f'{semantics.EX}AnyShape', 'queries': 1,
                                                  'reasons': ['the predicate a']}]})
    assert f'{semantics.EX}AnyShape' in said and 'classic' in said and 'the predicate a' in said
    assert '3 of 4 queries' in said
    assert 'sparql_fallback' in (ROOT / 'deploy_validation.sh').read_text()


@pytest.mark.parametrize('report', [
    {'engine': 'ladder', 'queries': {'ladder': 2, 'all': 2}, 'shapes': {'ladder': 2, 'all': 2}, 'fallback': []},
    {'engine': 'classic', 'queries': {'ladder': 0, 'all': 2}, 'shapes': {'ladder': 0, 'all': 2}, 'fallback': []},
    None])
def test_the_deploy_names_no_fallback_when_there_is_none(tmp_path, report):
    """Scenario "Nothing falls back"; a build of before the report has no file."""
    if report is None:
        said = subprocess.run(['bash', '-c', f'set -euo pipefail; . ./validation_job.sh; OUTPUTDIR="{tmp_path}" '
                               'sparql_fallback'], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    else:
        said = fallback_said(tmp_path, report)
    assert 'runs on classic' not in said


def test_the_chart_holds_manifests_only(tmp_path):
    """make helm copies the build's output into the chart and removes what is no manifest: helm refuses a template
    without apiVersion and kind, and the deploy fails (sparql-coverage.json, #1401)."""
    import yaml
    kms = ROOT / 'tests' / 'e2e-kms'
    subprocess.run([sys.executable, str(ROOT / 'create_sql_checks_from_shacl.py'), '--sparql-engine', 'ladder',
                    '-c', str(ROOT.parent / 'kms' / 'example' / 'context.jsonld'),
                    str(kms / 'shacl.ttl'), str(kms / 'knowledge.ttl')],
                   cwd=tmp_path, check=True, capture_output=True, env={**os.environ, 'PYTHONPATH': str(ROOT)})
    recipe = (ROOT / 'Makefile').read_text().split('\nhelm: build\n', 1)[1].split('\n\n', 1)[0]
    chart = tmp_path / 'chart'
    steps = [line.strip() for line in recipe.splitlines()]
    steps = [step for step in steps if step.split(' ', 1)[0] in ('mkdir', 'rm', 'cp') and 'Chart.yaml' not in step]
    lines = [step.replace('${HELM_DIR}', str(chart)).replace('${OUTPUTDIR}', str(tmp_path / 'output'))
             for step in steps]
    subprocess.run(['bash', '-ec', '\n'.join(lines)], check=True)
    templates = sorted((chart / 'templates').iterdir())
    assert templates
    for template in templates:
        # the chart's template directives: a line of its own goes, inline ones become a value
        text = re.sub(r'(?m)^\s*\{\{-?[^}]*-?\}\}\s*$\n?', '', template.read_text())
        text = re.sub(r'\{\{-?[^}]*-?\}\}', 'x', text)
        for document in yaml.safe_load_all(text):
            if document is not None:
                assert 'apiVersion' in document and 'kind' in document, template.name


def nameless(*parts, target='Machine'):
    """A shape which is a blank node: every parse of the file gives it another id."""
    return f'[] a sh:NodeShape ; sh:targetClass ex:{target} ; ' + ' ; '.join(parts) + ' .\n'


def construct(where):
    query = f'{semantics.PREFIXES}CONSTRUCT {{ $this ex:summary [ ngsild:hasValue ?text ] }} WHERE {{ {where} }}'
    return f'sh:rule [ a sh:SPARQLRule ; sh:construct """{query}""" ]'


ANY_WRITES = '$this ?a [ ngsild:hasValue ?v ] . FILTER(?a IN (ex:speed)) BIND(STR(?v) AS ?text)'
SPEED_WRITES = '$this ex:speed [ ngsild:hasValue ?v ] . BIND(STR(?v) AS ?text)'


def results(platform, output, ladder):
    """(alerts, attributes the rules write) of a build. The event of a blank-node shape holds its id, which is
    another one in every parse: it is left out."""
    database = sqlite3.connect(':memory:')
    platform[2].backup(database)
    database.create_function('REGEXP', 2, regexp)
    if ladder:
        sparql_ladder.register_sqlite(database)
    database.executescript((output / 'shacl-validation.sqlite').read_text())
    return (sorted(database.execute("SELECT resource, severity, `text` FROM alerts_bulk "
                                    "WHERE event LIKE 'SPARQLConstraintComponent%'").fetchall()),
            sorted(set(database.execute('SELECT entityId, name, attributeValue FROM attributes_insert_filter'))))


@pytest.mark.parametrize('parts, queries', [
    ([sparql(VARIABLE_PREDICATE)], 1),
    ([construct(ANY_WRITES)], 1),
    # refused for the constraint, and refused for the rule: the other query of the shape falls back with it
    ([sparql(VARIABLE_PREDICATE), construct(SPEED_WRITES)], 2),
    ([sparql(FAST), construct(ANY_WRITES)], 2),
], ids=['constraint', 'rule', 'both, the constraint refused', 'both, the rule refused'])
def test_a_shape_without_a_name_falls_back_too(platform, capsys, parts, queries):
    """Review of #1407: a blank node has another id in every parse, so a shape matched by its id was compiled by
    neither method while the build said it runs on classic."""
    shapes = nameless(*parts) + shape('OnShape', ON)
    name = re.sub(r'\W+', '-', f'nameless-{queries}-{len(parts[0])}-{parts[-1][:8]}')
    status, said, output = compile_kms(platform[0], name, shapes, 'ladder', capsys)
    assert status == 0, said
    _, _, classic = compile_kms(platform[0], name + '-classic', shapes, 'classic', capsys)
    found = results(platform, output, True)
    assert found == results(platform, classic, False)
    violations = sum(severity != 'ok' for _, severity, _ in found[0])
    on_alone = sum(severity != 'ok' for _, severity, _ in alerts_of_on(platform, capsys))
    assert (violations > on_alone) == any('sh:select' in part for part in parts)
    assert bool(found[1]) == any('sh:construct' in part for part in parts)
    report = coverage(output)
    assert report['queries'] == {'ladder': 1, 'all': queries + 1} and report['shapes'] == {'ladder': 1, 'all': 2}
    assert [entry['queries'] for entry in report['fallback']] == [queries]


def alerts_of_on(platform, capsys):
    folder = platform[0] / 'on-alone'
    if not folder.exists():
        compile_kms(platform[0], 'on-alone', shape('OnShape', ON), 'classic', capsys)
    return results(platform, folder / 'output', False)[0]


def test_two_shapes_without_a_name_are_told_apart(platform, capsys):
    """Only the refused one falls back; its name in the report is the same in every build."""
    shapes = nameless(sparql(VARIABLE_PREDICATE)) + nameless(sparql(FAST))
    names = []
    for run in ('first', 'second'):
        status, said, output = compile_kms(platform[0], f'two-nameless-{run}', shapes, 'ladder', capsys)
        assert status == 0, said
        report = coverage(output)
        assert report['queries'] == {'ladder': 1, 'all': 2} and report['shapes'] == {'ladder': 1, 'all': 2}
        names.append(report['fallback'][0]['shape'])
        assert names[-1] in said
    assert names[0] == names[1] and names[0].startswith('_:Machine-')


@pytest.mark.parametrize('method, shapes', [
    ('translate_sparql', shape('AnyShape', VARIABLE_PREDICATE)),
    ('translate_construct', f'ex:AnyShape a sh:NodeShape ; sh:targetClass ex:Machine ; {construct(ANY_WRITES)} .\n'),
])
def test_a_refused_shape_classic_does_not_compile_stops_the_build(platform, capsys, monkeypatch, method, shapes):
    """The guard: whatever makes classic miss a shape the ladder refused, the build never says it runs on classic."""
    original = getattr(build, method)
    monkeypatch.setattr(build, method, lambda *args, only, **more: original(*args, only={'another shape'}, **more))
    status, said, output = compile_kms(platform[0], f'guard-{method}', shapes, 'ladder', capsys)
    assert status == 1
    assert f'{semantics.EX}AnyShape' in said and '0 of 1' in said
    assert 'runs on classic' not in said
    assert not (output / 'shacl-validation.yaml').exists()


def test_filters_only_of_an_attribute_target_stop_the_build(platform, capsys):
    """Scenario "An attribute as the focus node" (#1423): the ladder refuses the target, and classic reads an attribute
    as $this only in the triple patterns of the top-level group. The build stops and names the shape; it never
    answers for the entities instead."""
    query = f'{semantics.PREFIXES}SELECT $this WHERE {{ FILTER NOT EXISTS {{ $this ex:trust ?t }} }}'
    shapes = f'ex:AttributeShape a sh:NodeShape ; sh:targetSubjectsOf ex:trust ; ' \
             f'sh:sparql [ sh:message "found" ; sh:select """{query}""" ] .\n' + shape('FastShape', FAST)
    status, said, _ = compile_kms(platform[0], 'attribute-filter-only', shapes, 'ladder', capsys)
    assert status == 1
    assert f'{semantics.EX}AttributeShape' in said and 'sh:targetSubjectsOf' in said
