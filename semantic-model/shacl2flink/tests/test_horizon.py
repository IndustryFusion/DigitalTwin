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
The time horizon of the aggregates over attribute history (lib/horizon.py):
the annotation, the window both engines write, and its SQLite oracle.
"""
import importlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import rdflib

from lib import horizon, shacl_construct_to_sql, shacl_sparql_to_sql, sparql_ladder, sparql_ladder_sql
from lib import configs, utils

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / 'tests' / 'sql-tests'
IFA = 'https://industry-fusion.com/aggregators/v0.9/'


@pytest.mark.parametrize('text, ms', [('PT1H', 3600000), ('P1D', 86400000), ('PT24H', 86400000),
                                      ('P1DT12H', 129600000), ('PT90S', 90000), ('PT0.5S', 500),
                                      ('P1W', 7 * 86400000), ('PT1H30M', 5400000)])
def test_a_horizon_is_an_xsd_duration(text, ms):
    assert horizon.milliseconds(text) == ms


@pytest.mark.parametrize('text', ['P1M', 'P1Y', 'PT', 'P', '1H', 'PT0S', 'P1DT', 'soon', 'PT0.0001S', 'PT0.0004S'])
def test_a_horizon_without_a_fixed_length_is_refused(text):
    with pytest.raises(horizon.HorizonError):
        horizon.milliseconds(text)


def test_a_horizon_is_refused_when_it_rounds_to_nothing():
    """A horizon is counted in ms: one that rounds to 0 ms is as nothing, one that rounds to 1 ms is not."""
    with pytest.raises(horizon.HorizonError, match='at least a millisecond'):
        horizon.milliseconds('PT0.0001S')
    assert horizon.milliseconds('PT0.0006S') == 1
    assert horizon.milliseconds('PT0.001S') == 1


def graph(turtle):
    g = rdflib.Graph()
    g.parse(data=f'@prefix ifa: <{IFA}> . @prefix sh: <http://www.w3.org/ns/shacl#> . '
                 f'@prefix xsd: <http://www.w3.org/2001/XMLSchema#> . @prefix ex: <http://example.com/> .\n{turtle}',
            format='turtle')
    return g


def test_the_rule_node_wins_over_the_shape_and_the_default():
    g = graph('ex:S ifa:horizon "PT2H"^^xsd:duration ; sh:rule ex:R . ex:R ifa:horizon "PT1H"^^xsd:duration .')
    ex = rdflib.Namespace('http://example.com/')
    assert horizon.of_rule(g, ex.R, ex.S) == 3600000
    assert horizon.of_rule(g, None, ex.S) == 7200000
    assert horizon.of_rule(g, ex.Other, ex.Nothing) == horizon.default_ms()


def test_two_horizons_on_one_rule_are_refused():
    g = graph('ex:R ifa:horizon "PT2H"^^xsd:duration, "PT1H"^^xsd:duration .')
    with pytest.raises(horizon.HorizonError):
        horizon.of_rule(g, rdflib.URIRef('http://example.com/R'), None)


def test_the_default_comes_from_the_chart_and_can_be_set():
    assert horizon.FALLBACK == 'PT24H'
    before = horizon.default, horizon.default_setting
    try:
        horizon.set_default('PT6H')
        assert horizon.default_ms() == 6 * 3600000
        with pytest.raises(horizon.HorizonError):
            horizon.set_default('P1M')
    finally:
        horizon.default, horizon.default_setting = before


def test_the_versions_cap_comes_from_the_chart_and_can_be_set():
    assert horizon.FALLBACK_VERSIONS == 'auto'
    before = horizon.versions
    try:
        horizon.set_versions('10')
        assert horizon.versions == 10
        horizon.set_versions('auto')
        assert horizon.versions == 100
        for wrong in ('0', '-1', 'many', '1.5'):
            with pytest.raises(horizon.HorizonError):
                horizon.set_versions(wrong)
    finally:
        horizon.versions = before


def test_the_cap_auto_is_a_tenth_of_the_mini_batch_size_of_the_statementset(monkeypatch):
    """auto = table.exec.mini-batch.size / 10, rounded down, at least 1; the size is the one the statementset
    is written with, so the two cannot drift."""
    statementset = utils.create_statementmap('x', [], [], [])
    sizes = [s['table.exec.mini-batch.size'] for s in statementset['spec']['sqlsettings']
             if 'table.exec.mini-batch.size' in s]
    assert sizes == [str(configs.MINI_BATCH_SIZE)]
    assert horizon.count('auto') == int(sizes[0]) // 10 == 100
    assert horizon.count(' Auto ') == 100
    for size, cap in ((1000, 100), (999, 99), (25, 2), (9, 1), (1, 1)):
        monkeypatch.setattr(configs, 'MINI_BATCH_SIZE', size)
        assert horizon.count('auto') == cap
    assert horizon.configured('aggregateVersions', 'none') == 'auto'


def test_the_window_carries_the_columns_of_the_attributes_table_but_offset_and_event_time():
    """The chart's attributes table (the generator's copy, test_state_pins_and_chart_drift) has the window's
    columns plus `offset` (the Kafka offset, read only by attributes_view's ORDER BY) and the computed
    `eventTime`; a column added to the table must be added to the window, or excluded here on purpose."""
    import re
    chart = (ROOT.parent.parent / 'helm' / 'charts' / 'sql-core' / 'templates' / 'core-tables.yaml').read_text()
    block = chart.split('  name: attributes\nspec:', 1)[1].split('  kafka:', 1)[0]
    columns = [c for c in re.findall(r"^    - '?(\w+)'?:", block, re.M) if c != 'watermark']
    assert [c for c in columns if c not in horizon.NOT_IN_WINDOW] == list(horizon.ATTRIBUTE_COLUMNS)
    assert set(horizon.NOT_IN_WINDOW) <= set(columns)
    columns = ', '.join(f'`{c}`' for c in horizon.ATTRIBUTE_COLUMNS)
    for sqlite in (True, False):
        text = horizon.window({'urn:a': 60000}, sqlite)
        assert text.startswith(f'SELECT {columns} FROM (') and 'eventTime' not in text
        # Flink reads the offset only for the Rank's tie-break (the later arrival of equal times), never carries it
        assert text.count('`offset`') == (0 if sqlite else 2)
        assert sqlite or '`offset` DESC) AS hz_n' in text


@pytest.fixture
def versions():
    before = horizon.versions
    yield lambda n: horizon.set_versions(n)
    horizon.versions = before


def prefixes_of(context):
    g = rdflib.Graph()
    g.parse(context, format='json-ld')
    return {prefix: rdflib.Namespace(ns) for prefix, ns in g.namespaces()}


def compile_both(folder):
    shacl, knowledgefile = str(folder / 'shacl.ttl'), str(folder / 'knowledge.ttl')
    prefixes = prefixes_of(str(folder / 'context.jsonld'))
    knowledge = rdflib.Graph()
    knowledge.parse(knowledgefile)
    # Reloaded: other unit tests replace functions in these modules and leave them replaced.
    sqlite_classic = importlib.reload(shacl_sparql_to_sql).translate(shacl, knowledgefile, prefixes)[0]
    construct = importlib.reload(shacl_construct_to_sql).translate(shacl, knowledge)
    sqlite_ladder, (flink_ladder, _, _), _ = sparql_ladder_sql.translate(shacl, knowledgefile, knowledge, prefixes)
    return sqlite_classic + construct[0], construct[1][0], sqlite_ladder, flink_ladder


def run(tool, *args, cwd):
    subprocess.run([sys.executable, str(ROOT / tool), *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, 'PYTHONPATH': str(ROOT)})


def written(scripts, sql, prepare=None):
    connection = sqlite3.connect(':memory:')
    connection.create_function('REGEXP', 2, lambda pattern, text: text is not None and
                               __import__('re').search(pattern, str(text)) is not None)
    if prepare:
        prepare(connection)
    for script in scripts + [sql]:
        connection.executescript(script)
    return sorted(set(connection.execute(
        "SELECT entityId, name, nodeType, valueType, datasetId, `type`, attributeValue "
        "FROM attributes_insert_filter").fetchall()))


def expected_rows(path):
    con = sqlite3.connect(':memory:')
    rows = []
    for line in path.read_text().splitlines():
        if line.strip():
            rows.append(con.execute(f'SELECT {line}').fetchone())
    return sorted(rows)


def platform(folder, tmp_path):
    for item in folder.iterdir():
        if item.name != 'output':
            (tmp_path / item.name).symlink_to(item.resolve())
    run('create_rdf_table.py', 'knowledge.ttl', cwd=tmp_path)
    run('create_core_tables.py', cwd=tmp_path)
    run('create_ngsild_tables.py', cwd=tmp_path)
    return [(tmp_path / 'output' / f'{name}.sqlite').read_text() for name in ('rdf', 'core', 'ngsild')]


CASES = [('kms-rules/test8', 'model1.jsonld', 'model1.jsonld_result'),
         ('sql-cases/aggregate-horizon', 'attributes.sql', 'expected-rules')]


@pytest.mark.parametrize('case, model, result', CASES)
def test_both_engines_count_within_the_window(case, model, result, tmp_path):
    """A version not newer than its attribute instance's newest time minus the horizon drops out, a deleted
    entity withdraws its aggregates, a version without observedAt counts by its write time ts, in both engines.
    Each rule reads the window of its own horizon: goodCount (PT2H on its shape) counts availabilityState
    over PT2H, the default-horizon SUM over the same attribute over PT24H."""
    folder = FIXTURES / case
    scripts = platform(folder, tmp_path)
    if model.endswith('.jsonld'):
        run('create_ngsild_models.py', 'shacl.ttl', 'knowledge.ttl', model, cwd=tmp_path)
        scripts.append((tmp_path / 'output' / 'ngsild-models.sqlite').read_text())
    else:
        scripts.append((folder / model).read_text())
    classic, _, ladder, _ = compile_both(folder)
    expected = expected_rows(folder / result)
    assert written(scripts, classic) == expected
    assert written(scripts, ladder, sparql_ladder.register_sqlite) == expected


def test_the_window_holds_at_most_the_newest_versions(versions, tmp_path):
    """kms-rules/test8 with a cap of 2: of every attribute instance only its newest two versions count."""
    versions('2')
    folder = FIXTURES / 'kms-rules/test8'
    scripts = platform(folder, tmp_path)
    run('create_ngsild_models.py', 'shacl.ttl', 'knowledge.ttl', 'model1.jsonld', cwd=tmp_path)
    scripts.append((tmp_path / 'output' / 'ngsild-models.sqlite').read_text())
    classic, flink_classic, ladder, flink_ladder = compile_both(folder)
    oee = 'https://industry-fusion.com/oee/v0.9/'
    expected = {('urn:cutter:1', 'totalCount'): '2', ('urn:cutter:1', 'availabilityTimeAgg'): '2',
                ('urn:cutter:1', 'goodCount'): '2', ('urn:cutter:2', 'totalCount'): '2',
                ('urn:cutter:2', 'availabilityTimeAgg'): '1', ('urn:cutter:2', 'goodCount'): '1'}
    for sql, prepare in ((classic, None), (ladder, sparql_ladder.register_sqlite)):
        rows = {(r[0], r[1].replace(oee, '')): r[6] for r in written(scripts, sql, prepare)}
        assert rows == expected
    for sql in ('\n'.join(flink_classic), '\n'.join(flink_ladder)):
        assert "WHERE hz_n <= 2) AS hzw JOIN" in sql
        assert "WHERE hz_n <= 100) AS hzw" not in sql


def test_a_version_kept_out_by_a_filter_still_anchors_the_window(tmp_path):
    """kms-rules/test4 model8: hasOutWorkpiece's newest version (2100) is outside the rule's time FILTER.
    The window of the attribute instance is anchored on its own newest version, 2100, so the 2023 versions
    are gone before the FILTER, and the rule counts nothing."""
    folder = FIXTURES / 'kms-rules/test4'
    scripts = platform(folder, tmp_path)
    run('create_ngsild_models.py', 'shacl.ttl', 'knowledge.ttl', 'model8.jsonld', cwd=tmp_path)
    scripts.append((tmp_path / 'output' / 'ngsild-models.sqlite').read_text())
    classic, _, ladder, _ = compile_both(folder)
    for sql, prepare in ((classic, None), (ladder, sparql_ladder.register_sqlite)):
        rows = {(r[0], r[1]): r[6] for r in written(scripts, sql, prepare)}
        assert rows.get(('urn:oee:1', 'https://industry-fusion.com/oee/v0.9/totalCount')) is None


def test_flink_keeps_the_standard_aggregates_over_the_window():
    _, flink_classic, _, flink_ladder = compile_both(FIXTURES / 'kms-rules/test8')
    for sql in ('\n'.join(flink_classic), '\n'.join(flink_ladder)):
        # the window: a Rank and a MAX per instance, joined; nothing correlated, so its readers share it
        assert 'ROW_NUMBER() OVER (PARTITION BY `id` ORDER BY hz_t DESC NULLS LAST, `offset` DESC)' in sql
        assert ') AS hzw JOIN (SELECT `id` AS hz_id, MAX(COALESCE(`observedAt`, `ts`)) AS hz_anchor' in sql
        assert 'UNNEST' not in sql and 'horizon_window' not in sql and 'LATERAL' not in sql
        assert 'JOIN attributes AS' not in sql and 'FROM attributes WHERE' in sql
        for gone in ('horizon_count', 'horizon_sum', 'horizon_min', 'horizon_max', 'horizon_avg'):
            assert gone not in sql
    classic = '\n'.join(flink_classic)
    assert 'COUNT(DISTINCT ' in classic and 'COUNT(' in classic and 'SUM(' in classic
    # one window per (attribute, horizon): hasOutWorkpiece with the rule's PT1H, availabilityState twice,
    # with the default PT24H (the SUM) and with the shape's PT2H (goodCount); the cap is auto = 100
    state = 'https://industry-fusion.com/oee/v0.9/availabilityState'
    workpiece = 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece'
    windows = {(workpiece, 3600000), (state, 86400000), (state, 7200000)}
    for name, ms in windows:
        assert horizon.window({name: ms}, False) in classic
    assert classic.count('AS hzw JOIN') == 3   # three rules, each reads its own window once
    assert 'CASE `name`' not in classic
    ladder = '\n'.join(flink_ladder)
    # the ladder: one window per horizon, its facts tagged with it (PH7200000), matched by the pattern rows
    for name, ms in windows:
        assert horizon.window({name: ms}, False) in ladder
        assert f"THEN 'PH{ms}'" in ladder
    assert 'CASE `name`' not in ladder
    assert 'COUNT(DISTINCT arg)' in ladder


def test_rules_of_one_horizon_over_an_attribute_share_its_window():
    """Two rules over one attribute with the same horizon get the same window SQL (Flink plans it once); with
    different horizons each its own. Classic, Flink."""
    import re
    from lib.bgp_translation_utils import create_attribute_table_expression, replace_attributes_table_expression
    ctx = {'group_by_vars': ['this']}

    def sql(alias, ms):
        table = create_attribute_table_expression(ctx, alias, rdflib.Variable('v'), 'urn:a')
        return replace_attributes_table_expression(
            f"FROM entities_view AS T JOIN {table} ON {alias}.name = 'urn:a' and {alias}.entityId = T.id", ['v'], ms)
    one, other, longer = sql('A', 7200000), sql('B', 7200000), sql('A', 86400000)
    expand = [utils.process_sql_dialect(text, False) for text in (one, other, longer)]
    windows = [re.search(r'JOIN \((SELECT .*)\) AS [AB] ON', text)[1] for text in expand]
    assert windows[0] == windows[1] != windows[2]
    assert "INTERVAL '0 02:00:00.000' DAY(3) TO SECOND(3)" in windows[0]
    assert "INTERVAL '1 00:00:00.000' DAY(3) TO SECOND(3)" in windows[2]


def test_ladder_history_leaves_name_their_horizon():
    assert sparql_ladder.history_source('PH7200000') == ('P', 7200000)
    assert sparql_ladder.history_source('RH60000') == ('R', 60000)
    assert sparql_ladder.history_source('PH') == ('P', None)
    for other in ('P', 'R', 'E', 'K', '', None):
        assert sparql_ladder.history_source(other) is None
    rows = [{'src': 'PH7200000', 'p': 'urn:a'}, {'src': 'PH86400000', 'p': 'urn:a'},
            {'src': 'RH7200000', 'p': 'urn:b'}, {'src': 'P', 'p': 'urn:c'}]
    text = sparql_ladder_sql.facts(sparql_ladder_sql.Dialect(False), rows)
    assert text.count('AS hzw JOIN') == 2
    assert horizon.window({'urn:a': 7200000, 'urn:b': 7200000}, False) in text
    assert horizon.window({'urn:a': 86400000}, False) in text and "FROM attributes_view" in text


def test_a_rule_without_an_aggregate_is_unchanged():
    """kms-rules/test3 has no GROUP BY: nothing of the horizon in its SQL."""
    for sql in compile_both(FIXTURES / 'kms-rules/test3'):
        text = sql if isinstance(sql, str) else '\n'.join(sql)
        assert 'horizon_' not in text and 'SQL_DIALECT_HZ' not in text and 'hz_' not in text


def test_the_window_macro_is_expanded():
    for sqlite in (True, False):
        text = utils.process_sql_dialect("COUNT(x.`id`) FROM (SQL_DIALECT_HZ_WINDOW{urn:a|60000}) AS x", sqlite)
        assert 'SQL_DIALECT' not in text
        if sqlite:
            assert text.startswith('COUNT(x.`id`) FROM (SELECT `id`')
            assert 'COALESCE(`observedAt`, `ts`)' in text and 'hz_t > hz_anchor - 60000' in text
        else:
            assert 'ROW_NUMBER() OVER (PARTITION BY `id`' in text
            assert "hza.hz_anchor - INTERVAL '0 00:01:00.000' DAY(3) TO SECOND(3)" in text


def test_the_build_warns_of_the_cap_once_a_window_is_written(versions):
    versions('7')
    horizon.windowed.clear()
    assert horizon.warning() is None
    horizon.window({'urn:a': 60000}, False)
    text = horizon.warning()
    assert 'newest 7 versions' in text and 'flink.aggregateVersions' in text and '--aggregate-versions' in text
    assert 'auto = table.exec.mini-batch.size / 10 = 100' in text
    horizon.window({'urn:a': 120000}, False)
    assert '(1 attributes read so)' in horizon.warning()


def test_the_warning_says_how_the_cap_shortens_each_horizon(versions):
    versions('100')
    horizon.windowed.clear()
    horizon.window({'urn:a': 86400000, 'urn:b': 7200000}, False)
    text = horizon.warning()
    assert 'loses its older versions before the horizon ends' in text
    assert 'horizon 2 h holds fully only if it changes at most once per 1.2 min' in text
    assert 'horizon 24 h holds fully only if it changes at most once per 14.4 min' in text
    assert text.index('horizon 2 h') < text.index('horizon 24 h')


# How SemForge (SemForge-SDK/semforge/target/deploy.py compiler) loads the
# compiler: shacl2flink on sys.path only while lib.query_check is imported,
# then every `lib` module and the path are taken away again. Nothing may import
# a `lib` module later, inside a function, and the chart's config must not be
# read relative to the working directory.
HOSTED = '''
import sys
import rdflib
where = sys.argv[1]
sys.path.insert(0, where)
import lib.query_check as check
sys.path.remove(where)
for name in [n for n in sys.modules if n == 'lib' or n.startswith('lib.')]:
    del sys.modules[name]
graph = rdflib.Graph()
graph.parse(sys.argv[2])
problems = check.check(graph, [sys.argv[2]])
print(len(check.expressions(graph)), [p.reason for p in problems])
'''


def test_the_compiler_checks_history_aggregates_when_hosted_outside_its_directory(tmp_path):
    """SemForge's package checks import lib.query_check from another working directory and drop `lib` from
    sys.modules after the import: a horizon window written while checking must not need a new import then."""
    shacl = FIXTURES / 'kms-rules' / 'test8' / 'shacl.ttl'
    out = subprocess.run([sys.executable, '-c', HOSTED, str(ROOT), str(shacl)], cwd=tmp_path,
                         capture_output=True, text=True, check=True, env=dict(os.environ, PYTHONPATH=''))
    count, problems = out.stdout.strip().split(' ', 1)
    assert int(count) > 0 and 'GROUP BY' in shacl.read_text()
    assert problems == '[]', out.stdout + out.stderr


def test_the_chart_config_is_read_beside_the_module_and_falls_back_without_it(monkeypatch, tmp_path):
    """helm/common.yaml is found from lib/horizon.py itself, not from the working directory; without the file
    the defaults hold."""
    assert Path(horizon.COMMON_YAML).resolve() == (ROOT.parent.parent / 'helm' / 'common.yaml').resolve()
    monkeypatch.chdir(tmp_path)
    assert horizon.configured('aggregateVersions', 'none') == 'auto'
    monkeypatch.setattr(horizon, 'COMMON_YAML', str(tmp_path / 'absent.yaml'))
    assert horizon.configured('aggregateHorizon', horizon.FALLBACK) == 'PT24H'
    assert horizon.configured('aggregateVersions', horizon.FALLBACK_VERSIONS) == 'auto'


@pytest.mark.parametrize('ms, literal', [
    (60000, "INTERVAL '0 00:01:00.000' DAY(3) TO SECOND(3)"),
    (500, "INTERVAL '0 00:00:00.500' DAY(3) TO SECOND(3)"),
    (129600000, "INTERVAL '1 12:00:00.000' DAY(3) TO SECOND(3)"),
    (999 * 86400000, "INTERVAL '999 00:00:00.000' DAY(3) TO SECOND(3)"),
    (1000 * 86400000 + 1, "(INTERVAL '999 00:00:00.000' DAY(3) TO SECOND(3) + "
                          "INTERVAL '1 00:00:00.001' DAY(3) TO SECOND(3))")])
def test_a_flink_horizon_is_a_day_time_interval(ms, literal):
    """Flink compares the anchor minus the horizon as a DAY(3) TO SECOND(3) interval, exact to the ms; a horizon
    longer than 999 days is a sum of them."""
    assert horizon.flink_interval(ms) == literal


def test_the_ladder_counts_no_join_of_a_window():
    """The join of a window (its versions with the anchor) is no join of the ladder: sparql_ladder_joins.py does
    not count it in the job's plan, so the build must not count it either."""
    rows = [{'src': 'PH7200000', 'p': 'urn:a'}, {'src': 'PH86400000', 'p': 'urn:b'}]
    text = sparql_ladder_sql.facts(sparql_ladder_sql.Dialect(False), rows)
    assert ' JOIN ' in text
    assert sparql_ladder_sql.count_joins(text) == 0
    assert sparql_ladder_sql.count_joins(text + ' JOIN x') == 1


# ---------------------------------------------------------------------------
# Every history table of an aggregating query reads a window
# ---------------------------------------------------------------------------

SHAPES = FIXTURES / 'sql-cases' / 'aggregate-horizon-shapes'
# the shape of SHAPES with a variable predicate, which the ladder refuses
VARIABLE_PREDICATE = 'VariablePredicateShape'
BARE = re.compile(r'\battributes\b(?![_\w])')


def packages():
    """Every package of the generator's tests: the SQL tests, the e2e KMS."""
    found = sorted(path.parent for path in FIXTURES.glob('*/*/shacl.ttl'))
    return found + [ROOT / 'tests' / 'e2e-kms']


def bare_reads(sql, sqlite):
    """The reads of the attributes table outside a window: a window reads it once in SQLite (its versions) and
    twice in Flink (its versions, its anchor), and nothing else may read it."""
    return len(BARE.findall(sql)) - sql.count('hz_n <=') * (1 if sqlite else 2)


@pytest.mark.parametrize('folder', packages(), ids=lambda path: f'{path.parent.name}/{path.name}')
def test_no_query_reads_the_bare_history(folder):
    """No SPARQL query of any test package, classic, reads the attributes table but through a window: a query
    without GROUP BY reads attributes_view, every history table of an aggregating one the window of its horizon,
    whatever form its pattern has."""
    shacl, knowledgefile = str(folder / 'shacl.ttl'), str(folder / 'knowledge.ttl')
    knowledge = rdflib.Graph()
    knowledge.parse(knowledgefile)
    context = folder / 'context.jsonld'
    prefixes = prefixes_of(str(context if context.exists() else FIXTURES / 'kms-rules' / 'test8' / 'context.jsonld'))
    sqlite_constraints, (flink_constraints, _, _) = importlib.reload(shacl_sparql_to_sql).translate(
        shacl, knowledgefile, prefixes)
    sqlite_rules, (flink_rules, _, _) = importlib.reload(shacl_construct_to_sql).translate(shacl, knowledge)
    assert bare_reads(sqlite_constraints + sqlite_rules, True) == 0
    assert bare_reads('\n'.join(flink_constraints + flink_rules), False) == 0
    assert 'SQL_DIALECT' not in sqlite_rules + '\n'.join(flink_rules)


def test_the_bare_history_is_counted():
    """bare_reads sees a bare read beside a window, in both dialects."""
    for sqlite in (True, False):
        window = horizon.window({'urn:a': 60000}, sqlite)
        assert bare_reads(f'FROM ({window}) AS A', sqlite) == 0
        assert bare_reads(f'FROM ({window}) AS A JOIN attributes AS B', sqlite) == 1
        assert bare_reads('FROM attributes_view AS A JOIN attributes_insert AS B', sqlite) == 0


def ladder_copy(tmp_path):
    """SHAPES without the shape the ladder refuses"""
    sys.path.insert(0, str(ROOT / 'tests' / 'e2e-kms'))
    try:
        from without_shapes import without
    finally:
        sys.path.pop(0)
    g = rdflib.Graph()
    g.parse(SHAPES / 'shacl.ttl')
    target = tmp_path / 'ladder'
    target.mkdir()
    without(g, [VARIABLE_PREDICATE]).serialize(str(target / 'shacl.ttl'), format='turtle')
    for name in ('knowledge.ttl', 'context.jsonld'):
        (target / name).symlink_to(SHAPES / name)
    return target


def test_every_form_of_an_aggregating_query_reads_the_window(tmp_path):
    """sql-cases/aggregate-horizon-shapes: (a) a variable predicate, (b) a relationship read from its bound
    object and (c) the first table of a group in an OPTIONAL each count within the window of PT1H: classic
    writes the expected attributes of all three, the ladder the same for (b) and (c), which it compiles."""
    (tmp_path / 'platform').mkdir()
    scripts = platform(SHAPES, tmp_path / 'platform')
    scripts.append((SHAPES / 'attributes.sql').read_text())
    expected = expected_rows(SHAPES / 'expected-rules')
    knowledge = rdflib.Graph()
    knowledge.parse(str(SHAPES / 'knowledge.ttl'))
    classic = importlib.reload(shacl_construct_to_sql).translate(str(SHAPES / 'shacl.ttl'), knowledge)[0]
    assert written(scripts, classic) == expected
    # the ladder refuses a variable predicate, so it is no form the two could disagree on
    with pytest.raises(sparql_ladder.UnsupportedQuery, match='does not support the predicate attribute'):
        sparql_ladder_sql.translate(str(SHAPES / 'shacl.ttl'), str(SHAPES / 'knowledge.ttl'), knowledge,
                                    prefixes_of(str(SHAPES / 'context.jsonld')))
    folder = ladder_copy(tmp_path)
    ladder, (flink_ladder, _, _), _ = sparql_ladder_sql.translate(
        str(folder / 'shacl.ttl'), str(folder / 'knowledge.ttl'), knowledge,
        prefixes_of(str(SHAPES / 'context.jsonld')))
    goodcount = 'https://industry-fusion.com/oee/v0.9/goodCount'
    assert written(scripts, ladder, sparql_ladder.register_sqlite) == [row for row in expected if row[1] != goodcount]
    assert bare_reads(ladder, True) == 0 and bare_reads('\n'.join(flink_ladder), False) == 0


def test_a_variable_predicate_reads_the_window_of_every_attribute():
    """A variable predicate has no one name: its window cuts the instances of every attribute (an instance is of
    one attribute, so each is cut as by the window of its name), in both dialects; the warning says so."""
    horizon.windowed.clear()
    for sqlite in (True, False):
        every = horizon.window({None: 3600000}, sqlite)
        named = horizon.window({'urn:a': 3600000}, sqlite)
        assert '`name` IN' not in every
        assert every == named.replace(" WHERE `name` IN ('urn:a')", '')
        macro = 'FROM (SQL_DIALECT_HZ_WINDOW{|3600000}) AS X'
        assert utils.process_sql_dialect(macro, sqlite) == f'FROM ({every}) AS X'
    with pytest.raises(ValueError):
        horizon.window({None: 3600000, 'urn:a': 3600000}, False)
    assert '(1 attributes and every attribute of a variable predicate read so)' in horizon.warning()


@pytest.mark.parametrize('form, alias', [('a', 'THISANYATTRIBUTEATTRIBUTETABLE'),
                                         ('b', 'OTHERHAS_OUT_WORKPIECETABLE'),
                                         ('c', 'THISHAS_OUT_WORKPIECETABLE')])
def test_the_forms_that_read_the_bare_history_before(form, alias):
    """The tables the review found without a window, classic: each is a window of PT1H now."""
    knowledge = rdflib.Graph()
    knowledge.parse(str(SHAPES / 'knowledge.ttl'))
    _, (flink, _, _) = importlib.reload(shacl_construct_to_sql).translate(str(SHAPES / 'shacl.ttl'), knowledge)
    name = {'a': 'goodCount', 'b': 'totalCount', 'c': 'availabilityTimeAgg'}[form]
    sql = next(text for text in flink if f"oee/v0.9/{name}' as name" in text)
    assert f'attributes AS {alias}' not in sql
    assert re.search(rf"hz_anchor - INTERVAL '0 01:00:00.000' DAY\(3\) TO SECOND\(3\)\) AS {alias}\b", sql)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

SPARQL_ONLY = '''
ex:Shape a sh:NodeShape ; sh:targetClass ex:Machine ; ifa:horizon "P1M" ;
    sh:sparql [ sh:message "m" ;
        sh:select """SELECT $this WHERE {
            $this <http://example.com/p> [ <https://uri.etsi.org/ngsi-ld/hasValue> ?v ] }""" ] .
'''


def test_an_invalid_horizon_on_a_shape_of_constraints_stops_the_ladder():
    """ifa:horizon on a shape with only sh:sparql constraints is checked by the ladder too, as by classic."""
    g = graph(SPARQL_ONLY)
    prefixes = {'sh': rdflib.Namespace('http://www.w3.org/ns/shacl#'),
                'rdfs': rdflib.Namespace('http://www.w3.org/2000/01/rdf-schema#')}
    with pytest.raises(horizon.HorizonError, match="'P1M'"):
        sparql_ladder.constraint_rules(g, prefixes, set())
    g.set((rdflib.URIRef('http://example.com/Shape'), rdflib.URIRef(IFA + 'horizon'), rdflib.Literal('PT1H')))
    assert len(sparql_ladder.constraint_rules(g, prefixes, set())) == 1


def test_a_cap_of_zero_in_the_chart_is_refused(monkeypatch, tmp_path):
    """aggregateVersions: 0 is a value, not an absent one: the cap is refused with the setting's name, when it
    is used, not when the module is loaded."""
    chart = tmp_path / 'common.yaml'
    chart.write_text('flink:\n  aggregateVersions: 0\n  aggregateHorizon: P1M\n')
    monkeypatch.setattr(horizon, 'COMMON_YAML', str(chart))
    assert horizon.configured('aggregateVersions', 'auto') == '0'
    monkeypatch.setattr(horizon, 'versions', None)
    with pytest.raises(horizon.HorizonError, match='flink.aggregateVersions of helm/common.yaml'):
        horizon.cap()
    with pytest.raises(horizon.HorizonError, match='flink.aggregateVersions'):
        horizon.window({'urn:a': 60000}, False)
    monkeypatch.setattr(horizon, 'default', horizon.configured('aggregateHorizon', 'PT24H'))
    monkeypatch.setattr(horizon, 'default_setting', horizon.HORIZON_SETTING)
    with pytest.raises(horizon.HorizonError, match="flink.aggregateHorizon of helm/common.yaml: .*'P1M'"):
        horizon.default_ms()
    with pytest.raises(horizon.HorizonError, match='--aggregate-versions'):
        horizon.set_versions('0')
    with pytest.raises(horizon.HorizonError, match='--aggregate-horizon'):
        horizon.set_default('P1M')


def _without_coverage(**extra):
    """The environment for a subprocess that runs a copy of lib outside the source tree: without pytest-cov's
    subprocess hooks, which would otherwise measure that copy and count it against the coverage gate."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('COV_CORE_') and k != 'COVERAGE_PROCESS_START'}
    env.update(extra)
    return env


def test_a_wrong_setting_does_not_stop_the_import(tmp_path):
    """The compiler is imported by other tools (SemForge: lib.query_check): a wrong setting in the chart is no
    error when the module loads; the build names it (create_sql_checks_from_shacl.py, below)."""
    chart = tmp_path / 'common.yaml'
    chart.write_text('flink:\n  aggregateVersions: many\n  aggregateHorizon: P1M\n')
    source = (ROOT / 'lib' / 'horizon.py').read_text().replace(
        "COMMON_YAML = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../helm/common.yaml')",
        f"COMMON_YAML = {str(chart)!r}")
    assert str(chart) in source
    lib = tmp_path / 'hosted' / 'lib'
    shutil.copytree(ROOT / 'lib', lib)
    (lib / 'horizon.py').write_text(source)
    out = subprocess.run([sys.executable, '-c', 'import lib.query_check, lib.horizon as h; print(h.versions)'],
                         cwd=lib.parent, capture_output=True, text=True, env=_without_coverage(PYTHONPATH=''))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == 'None'


@pytest.mark.parametrize('option, value, setting', [('--aggregate-versions', '0', '--aggregate-versions'),
                                                    ('--aggregate-horizon', 'PT0.0001S', '--aggregate-horizon')])
def test_a_wrong_setting_stops_the_build_with_its_name(option, value, setting, tmp_path):
    folder = FIXTURES / 'kms-rules' / 'test3'
    out = subprocess.run([sys.executable, str(ROOT / 'create_sql_checks_from_shacl.py'), option, value,
                          '-c', str(folder / 'context.jsonld'), str(folder / 'shacl.ttl'),
                          str(folder / 'knowledge.ttl')], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, 'PYTHONPATH': str(ROOT)})
    assert out.returncode == 1
    assert out.stderr.startswith(f'ERROR: {setting}: ') and 'Traceback' not in out.stderr
    assert not (tmp_path / 'output').exists()
