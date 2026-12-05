#
# Copyright (c) 2026 Intel Corporation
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
Deleting an entity must retract the alerts raised against it.

Reported from a running cluster: deleting an object left its alerts standing
and produced new ones reading

    Model validation for relationship ...hasCartridge failed for urn:filter:1 .
    Found -1 relationships instead of [1, 1]!

-1 is the diagnosis. The count is `SUM(CASE WHEN ... THEN 1 ELSE 0 END)`, whose
every term is 0 or 1, so in batch it cannot go below zero -- which is exactly
why the SQLite oracle and the pyshacl comparison agreed throughout while Flink
was wrong. On Flink the same expression is an incremental aggregate over a
changelog, and it reads -1 when it has applied one more retraction than it has
accumulations for that group.

What this file pins is the GROUPING half of that: a deleted entity must empty
its group rather than migrate to a muted one. It is asserted on the generated
SQL rather than end to end because the failure needs an hour of wall clock to
appear, and the e2e runs minutes after a deploy.

The views are live-only (filtered after the dedup), so a delete reaches the
joins and aggregates as a retraction and frees their state, and the job runs
without a state TTL. That replaced the earlier repair by expiry, where
kafka-connect was bounced every ttl/2 so Debezium rebuilt every live key before
its state aged out. The redundant `deleted` predicates downstream of the views
stay for now; the tests below on edeleted still hold.

The behaviour these settings produce is covered by
tests/sql-tests/sql-cases/deleted-entities (batch semantics) and by the
deletion tests in the Flink e2e (the changelog path).
"""

import pathlib
import re

import ruamel.yaml

import create_ngsild_tables
import lib.configs as configs
import lib.shacl_properties_to_sql as props


def test_the_views_and_the_job_set_no_state_ttl(tmp_path):
    """
    Nothing in the validation expires: no STATE_TTL hint on the views, no
    table.exec.state.ttl on the job, and no helm value for either. A state TTL
    makes the next row of an expired key an INSERT, so the -U that withdraws
    the previous value is never emitted, and it needed a periodic re-snapshot
    to re-feed every key in time.
    """
    flink, _ = _generated_views(tmp_path)
    for name in ('attributes_view', 'entities_view'):
        assert 'STATE_TTL' not in flink[name], f'{name} carries a STATE_TTL hint'
    for name in ('flink_ttl', 'view_state_ttl', 'shacl_state_ttl'):
        assert not hasattr(configs, name), f'lib.configs.{name} is back'
    values = (pathlib.Path(__file__).parents[3] / 'helm' / 'values.yaml.gotmpl').read_text()
    for name in ('viewTtl', 'shaclTtl'):
        assert not re.search(rf'^\s+{name}:', values, re.MULTILINE), f'flink.{name} is back'


def _generated_views(tmp_path):
    """attributes_view and entities_view as generated, for Flink and SQLite."""
    import create_core_tables
    create_ngsild_tables.main(output_folder=str(tmp_path))
    create_core_tables.main()
    flink = {}
    for document in ((tmp_path / 'ngsild.yaml').read_text(),
                     pathlib.Path('output/core.yaml').read_text()):
        try:
            for section in ruamel.yaml.YAML(typ='safe').load_all(document):
                if section and 'sqlstatement' in section.get('spec', {}):
                    flink[section['spec']['name']] = section['spec']['sqlstatement']
        except ruamel.yaml.YAMLError:
            pass  # the files end with Helm directives
    sqlite = (tmp_path / 'ngsild.sqlite').read_text() + \
        pathlib.Path('output/core.sqlite').read_text()
    return flink, sqlite


def test_views_are_live_only(tmp_path):
    """
    attributes_view and entities_view carry live rows only. The filter sits
    AFTER the dedup -- the dedup must still see the deleted=true row so that
    it replaces the live one -- so downstream a delete is a pure retraction.
    Joins and aggregates then free the rows of a deleted entity or attribute
    instead of keeping a deleted row in their state forever, which is what
    lets the job run without a state TTL.
    """
    flink, sqlite = _generated_views(tmp_path)
    for name in ('attributes_view', 'entities_view'):
        assert name in flink, f'{name} was not generated'
        inner, outer = flink[name].split('FROM (', 1)[1].split('WHERE rownum', 1)
        assert re.fullmatch(r' = 1 AND COALESCE\(`deleted`, false\) = false\s*', outer), \
            f'{name} is not live-only after the dedup: {outer.strip()!r}'
        assert 'deleted' not in inner.split('rownum', 1)[1], \
            f'{name} filters deleted rows BEFORE the dedup, so a delete never retracts'
    for name in ('attributes_view', 'entities_view'):
        view = sqlite.split(f'CREATE VIEW `{name}` AS', 1)[1].split(';', 1)[0]
        assert view.rstrip().endswith('WHERE rownum = 1 AND COALESCE(`deleted`, 0) = 0'), \
            f'the SQLite oracle of {name} is not live-only like the Flink view'


def test_chart_attributes_view_is_live_only():
    """The sql-core chart deploys attributes_view; it must filter like the generator."""
    chart = pathlib.Path(__file__).parents[3] / 'helm' / 'charts' / 'sql-core' / \
        'templates' / 'core-tables.yaml'
    view = chart.read_text().split('name: attributes_view\n')[1].split('---')[0]
    assert 'WHERE rownum = 1 AND COALESCE(`deleted`, false) = false;' in view


def _generated_checks():
    """The relationship and property checks, exactly as generated."""
    flink_relationship, _ = props.create_relationship_sql()
    flink_property, _ = props.create_property_sql()
    return {'relationship': flink_relationship, 'property': flink_property}


def test_count_checks_do_not_group_by_edeleted():
    """
    `edeleted` as a grouping key means a deleted entity MIGRATES its rows from
    group (id, false) to group (id, true) instead of emptying the first, and
    the `NOT edeleted` in the HAVING then mutes only the new group. The old one
    is retracted only if every row it holds is retracted -- which is what stops
    happening once state expires. A retraction landing in a group whose
    accumulator was rebuilt from fewer rows is what produced "-1".
    """
    for name, sql in _generated_checks().items():
        # The grouping right before each HAVING: a GROUP BY without one, as
        # in the class member lookup of the property base, is not a count.
        clauses = re.findall(r'GROUP\s+BY\s((?:(?!GROUP\s+BY).)*?)\sHAVING', sql,
                             re.IGNORECASE | re.DOTALL)
        assert clauses, f'{name}: no GROUP BY ... HAVING found to check'
        for group_by in clauses:
            assert 'edeleted' not in group_by.lower(), \
                f'{name}: edeleted is a grouping key again in {group_by.strip()}'


def test_count_checks_read_edeleted():
    """
    A count of zero means two different things and the count cannot tell them
    apart: an entity that is alive and has lost its mandatory attribute must
    alert, and an entity that has been deleted must not. Only `edeleted`
    separates them, so every counting HAVING has to read it.

    Filtering deleted entities out of A1 was tried instead, and made
    correctness depend on the rows disappearing and a retraction propagating
    through a LEFT JOIN and a COUNT(DISTINCT). Deleting the kms model in
    Scorpio then raised thirteen CountConstraint alerts that never cleared,
    while every row-level check -- each carrying `NOT edeleted` -- stayed
    correctly silent.
    """
    for name, sql in _generated_checks().items():
        clauses = re.findall(r'HAVING\s(.*?)(?:UNION\s+ALL|$)', sql,
                             re.IGNORECASE | re.DOTALL)
        assert clauses, f'{name}: no HAVING found to check'
        for having in clauses:
            assert 'edeleted' in having.lower(), \
                f'{name}: a counting HAVING ignores edeleted, so it cannot ' \
                f'tell "attribute gone" from "entity gone": {having.strip()[:120]}'


def test_edeleted_is_aggregated_not_filtered_in_counts():
    """
    Reading `edeleted` in a HAVING only works if it is aggregated. A bare
    column reference there would have to be a grouping key, which is the
    migration bug test_count_checks_do_not_group_by_edeleted exists to prevent.
    """
    for name, sql in _generated_checks().items():
        for having in re.findall(r'HAVING\s(.*?)(?:UNION\s+ALL|$)', sql,
                                 re.IGNORECASE | re.DOTALL):
            if 'edeleted' not in having.lower():
                continue
            assert re.search(r'(MAX|MIN|SUM|COUNT)\s*\([^)]*edeleted',
                             having, re.IGNORECASE), \
                f'{name}: edeleted appears unaggregated in a HAVING, which ' \
                f'forces it into the GROUP BY: {having.strip()[:120]}'


def test_counted_expressions_exclude_deleted_entities():
    """A count must count live data, not merely decline to report.

    `edeleted` in the HAVING decides whether to raise the alert; it does not
    change what was counted. With rows for a deleted incarnation left in A1 --
    which is deliberate, so the flag is there to read -- and only `adeleted`
    tested inside the CASE, those rows kept contributing. Deleting a model and
    reinstalling it under the same ids then reported "Found 2 relationships"
    for hasCartridge, hasFilter and hasXXXWorkpiece, each of which had exactly
    one row in tsdb. The duplicate was in the accumulator, not in the data.

    So every SUM/COUNT that counts attribute rows has to exclude deleted
    entities in the counted expression itself. A shared join chain
    (lib/shared_joins.py) counts the column `citem`, so there the counted
    expression is the one that fills it.
    """
    for name, sql in _generated_checks().items():
        counted = re.findall(r'(?:SUM|COUNT)\s*\(\s*(?:DISTINCT\s+)?CASE\s+WHEN(.*?)THEN',
                             sql, re.IGNORECASE | re.DOTALL)
        counted += re.findall(r'CASE\s+WHEN\s+K\.kind\s*=\s*0\s+THEN\s+CASE\s+WHEN(.*?)THEN',
                              sql, re.IGNORECASE | re.DOTALL)
        assert counted, f'{name}: no counted CASE expression found to check'
        for cond in counted:
            # Only the ones that count attributes; other CASEs may exist.
            if 'adeleted' not in cond.lower():
                continue
            assert 'edeleted' in cond.lower(), \
                f'{name}: a counted expression tests adeleted but not edeleted, so ' \
                f'rows of a deleted entity still contribute: {" ".join(cond.split())[:110]}'
