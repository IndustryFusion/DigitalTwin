#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Two regression guards born from live debugging.

No state TTL: the validation job sets no table.exec.state.ttl and its SQL
carries no STATE_TTL hint. Its views are live-only, so deletes retract their
state and nothing has to expire. A TTL needed a periodic Debezium re-snapshot
to re-feed every key, and a '0d' pin on every input that must not expire --
a missing pin surfaced as rules that silently stopped firing about one TTL
after the last full re-sync. Both are gone, and these tests keep a TTL from
coming back halfway.

Chart drift: helm/charts/sql-core/templates/core-tables.yaml is a
hand-maintained copy of what create_core_tables.py generates. Fixing the
generator does NOT fix a cluster deployed from the chart -- that exact
drift shipped once already -- so the load-bearing lines of the chart are
asserted here against the same expectations the generator tests use.
"""
import pathlib

import lib.shacl_properties_to_sql
import lib.utils


def test_property_bases_carry_no_state_ttl_hint():
    context = lib.shacl_properties_to_sql.attribute_level_context()
    assert not any('STATE_TTL' in str(v) for v in context.values())
    relationship, _ = lib.shacl_properties_to_sql.create_relationship_sql()
    prop, _ = lib.shacl_properties_to_sql.create_property_sql()
    assert 'STATE_TTL' not in relationship and 'STATE_TTL' not in prop


def test_the_statementset_sets_no_state_ttl():
    statementset = lib.utils.create_statementmap('shacl-validation', [], [], ['ns/cm'],
                                                 enable_checkpointing=True)
    keys = {k for setting in statementset['spec']['sqlsettings'] for k in setting}
    assert 'table.exec.state.ttl' not in keys


def test_the_chart_carries_no_state_ttl_hint():
    assert 'STATE_TTL' not in _chart_text()


def _chart_text():
    chart = pathlib.Path(__file__).resolve().parents[3] / \
        'helm' / 'charts' / 'sql-core' / 'templates' / 'core-tables.yaml'
    return chart.read_text()


def _chart_attributes_view():
    return _chart_text().split('name: attributes_view\n')[1].split('---')[0]


def test_chart_attributes_view_matches_generator_ordering():
    """The dedup ordering is the event-time contract; the chart copy must
    carry the same clause the generator emits (see
    test_attribute_dedup_semantics for the generator side): a top-1 Rank on
    the event time with the write time and the Kafka offset as tie-breaks."""
    assert 'ORDER BY `eventTime` DESC, `ts` DESC, `offset` DESC)' in _chart_attributes_view()


def _chart_attributes_table():
    """The `attributes` BeamSqlTable body.

    `name: attributes` appears twice per document -- once under metadata, once
    under spec -- and str.split splits on EVERY occurrence, so [1] is the
    eight-character gap between them. The fields live after the second one.
    An earlier version of this guard read that gap and asserted against it,
    which passed no matter what the chart said.
    """
    return _chart_text().split('name: attributes\n')[2].split('---')[0]


def test_chart_attributes_table_reads_the_offset():
    """The view's last tie-break, declared as the generator declares it."""
    assert "'offset': BIGINT METADATA VIRTUAL" in _chart_attributes_table(), \
        'the attributes table does not read the offset the view orders by'


def test_chart_attributes_table_declares_the_event_time_rowtime():
    attributes = _chart_attributes_table()
    assert "'observedAt': TIMESTAMP(3)" in attributes
    assert "'eventTime': AS COALESCE(`observedAt`, `ts`)" in attributes, \
        'the chart does not declare the eventTime computed column'
    assert 'watermark' in attributes.lower(), \
        'the chart lost the eventTime rowtime the generator declares'
