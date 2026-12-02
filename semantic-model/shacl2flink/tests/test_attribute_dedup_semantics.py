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
The views are a top-1 Rank on the event time, with the write time and the
Kafka offset as tie-breaks.

`attributes_view` is what turns a stream of attribute rows into a changelog:
one row per live attribute, ordered by event time; `entities_view` does the
same per entity. Three properties of the operator behind them are load-bearing.

Liveness under mini-batch. With ONE rowtime sort column Flink compiles the view
into a rowtime Deduplicate, and under mini-batch that operator flushes its
bundle only when a watermark from the same topic crosses the end of the
allow-latency window. The last records of a burst then wait for the next
record on that topic; in a local reproduction of the e2e delete cycle a
deleted entity's alert stayed open until the next write. A second sort column
makes it a top-1 Rank, which has no bundle.

Ties. Same-instant records are real -- the bridge stamps records lacking an
observedAt with its receive time, and a snapshot re-emission repeats its
record's timestamp exactly. A Rank keeps the INCUMBENT on a tie and replaces
only on a strictly greater key. Measured on urn:filter:1 hasStrength when the
view had no tie-break: it latched a deleted=true row, four later re-emissions
of the live value tied and lost, and the count constraint reported "Found 0
properties instead of [1, 1]". So the write time `ts` is the second sort
column and the Kafka offset the last: a later write wins, as it did in the
Deduplicate. The write time alone is not enough: the records of one producer
batch share it, and a delete and a re-creation stamped with the same
timestamp tie on both times; only the offset, which grows with every write to
the partition of the key, puts the later one first.

Soundness. From Flink 2.1, a top-1 ROW_NUMBER whose ORDER BY is not a single
time attribute is wrongly declared INSERT_ONLY and its retractions are
silently dropped. The platform runs 1.20, where the Rank is sound; this form
must be revisited before a move to 2.x. See
bug-reports/flink-2.1-topn-lost-retraction/README.md.

A NOTE ON LATENESS. Declaring the rowtime does NOT make old records "late" and
discarded. Only time-based operators -- windows, interval and temporal joins,
windowed TopN, CEP -- consume a watermark, and nothing here windows; the Rank
compares sort keys only. The regression
once blamed on lateness had a different cause -- observedAt lived in the Kafka
record timestamp, so retention.ms, a wall-clock STORAGE policy, deleted records
on contact (logStart == logEnd). That is why event time now travels in the
payload and `ts` is the write time.
"""

import pathlib

import ruamel.yaml

import create_core_tables
import create_ngsild_tables


def _tables(document):
    """{table spec name: [field dicts]} from a generated table document.

    Parsed leniently: these files end with Helm template directives, which are
    not YAML, so the loader raises once it reaches them. Everything before that
    point is what we came for.
    """
    tables = {}
    try:
        for section in ruamel.yaml.YAML(typ='safe').load_all(document):
            if not section or 'spec' not in section:
                continue
            spec = section['spec']
            if 'fields' in spec:
                tables[spec.get('name')] = spec['fields']
    except ruamel.yaml.YAMLError:
        pass
    return tables


def _core_tables():
    """create_core_tables.py writes to its own output folder, not a given one."""
    create_core_tables.main()
    return _tables(pathlib.Path('output/core.yaml').read_text())


def _field_names(fields):
    return {name.strip('`') for field in fields for name in field}


def _field_value(fields, wanted):
    for field in fields:
        for name, value in field.items():
            if name.strip('`').lower() == wanted:
                return value
    return None


def test_attributes_declares_a_rowtime_on_the_event_time():
    """The event time stays a rowtime; the job's mini-batch is rowtime-driven."""
    tables = _core_tables()
    assert 'attributes' in tables, 'create_core_tables.py emitted no attributes table'
    watermark = _field_value(tables['attributes'], 'watermark')
    assert watermark is not None, 'attributes declares no watermark'
    assert 'eventTime' in watermark, \
        f'the rowtime must be the event time, got {watermark!r}'


def test_the_event_time_falls_back_to_the_write_time():
    """A writer that sets no observedAt -- the `synced` writeback, for one --
    would otherwise order by NULL, lose every comparison and never win."""
    tables = _core_tables()
    event_time = _field_value(tables['attributes'], 'eventtime')
    assert event_time is not None, 'attributes carries no eventTime column'
    assert 'COALESCE' in event_time and 'observedAt' in event_time and 'ts' in event_time, \
        f'eventTime must be COALESCE(observedAt, ts), got {event_time!r}'


def test_both_timestamp_columns_are_still_there():
    """observedAt is the event time (data); ts is the write time (transport)."""
    names = _field_names(_core_tables()['attributes'])
    assert 'observedAt' in names
    assert 'ts' in names


def test_the_attributes_table_reads_the_kafka_offset():
    """The offset breaks a tie of both times; it is a read-only metadata
    column, and the SQLite table has none (its rowid takes its place)."""
    fields = _core_tables()['attributes']
    assert _field_value(fields, 'offset') == 'BIGINT METADATA VIRTUAL'
    sqlite = pathlib.Path('output/core.sqlite').read_text()
    table = sqlite.split('CREATE TABLE `attributes` (')[1].split(';')[0]
    assert '`offset`' not in table


def test_the_entities_table_reads_the_kafka_offset(tmp_path):
    create_ngsild_tables.main(output_folder=str(tmp_path))
    tables = _tables((tmp_path / 'ngsild.yaml').read_text())
    assert _field_value(tables['entities'], 'offset') == 'BIGINT METADATA VIRTUAL'
    sqlite = (tmp_path / 'ngsild.sqlite').read_text()
    assert '`offset`' not in sqlite


def test_entities_declares_a_rowtime_too(tmp_path):
    """entities_view orders on `ts`, the write time and its rowtime."""
    create_ngsild_tables.main(output_folder=str(tmp_path))
    tables = _tables((tmp_path / 'ngsild.yaml').read_text())
    entities = [name for name in tables if name and 'entities' in name]
    assert entities, 'create_ngsild_tables.py emitted no entities table'
    for name in entities:
        assert 'watermark' in _field_names(tables[name]), \
            f'{name} lost its rowtime'


def test_alerts_bulk_keeps_its_watermark():
    """The alerting path genuinely windows, and is untouched by this."""
    tables = _core_tables()
    assert 'watermark' in _field_names(tables['alerts_bulk'])


def _view_statements(document):
    """{view spec name: sqlstatement} from a generated table document."""
    views = {}
    try:
        for section in ruamel.yaml.YAML(typ='safe').load_all(document):
            if not section or 'spec' not in section:
                continue
            spec = section['spec']
            if 'sqlstatement' in spec:
                views[spec.get('name')] = spec['sqlstatement']
    except ruamel.yaml.YAMLError:
        pass
    return views


def _attributes_view():
    create_core_tables.main()
    return _view_statements(pathlib.Path('output/core.yaml').read_text())['attributes_view']


def _order_by(statement):
    return statement.split('ORDER BY')[1].split(') AS rownum')[0].strip()


def test_the_view_orders_by_the_event_time_then_the_write_time_then_the_offset():
    """Event time first; the write time and then the offset break a tie for
    the later write."""
    assert _order_by(_attributes_view()) == '`eventTime` DESC, `ts` DESC, `offset` DESC'


def test_the_oracle_orders_as_the_view():
    """SQLite: the event time, the write time, then the insertion order."""
    create_core_tables.main()
    sqlite = pathlib.Path('output/core.sqlite').read_text()
    view = sqlite.split('CREATE VIEW `attributes_view` AS')[1].split(';')[0]
    assert _order_by(view) == 'COALESCE(`observedAt`, `ts`) DESC, ts DESC, rowid DESC'


def test_the_views_are_a_rank_not_a_rowtime_deduplicate(tmp_path):
    """A single rowtime sort column compiles into a rowtime Deduplicate, whose
    mini-batch bundle waits for the next record on the same topic. Both views
    need a second sort column."""
    create_ngsild_tables.main(output_folder=str(tmp_path))
    views = _view_statements((tmp_path / 'ngsild.yaml').read_text())
    views['attributes_view'] = _attributes_view()
    assert 'entities_view' in views, 'no entities view generated'
    for name in ('attributes_view', 'entities_view'):
        order_by = _order_by(views[name])
        assert ',' in order_by, \
            f'{name} sorts on one column and becomes a rowtime Deduplicate: ORDER BY {order_by}'


def test_entities_view_orders_by_ts_then_the_offset(tmp_path):
    """entities has no event time but the write time; the offset breaks a
    tie and makes it a Rank. It is not projected."""
    create_ngsild_tables.main(output_folder=str(tmp_path))
    views = _view_statements((tmp_path / 'ngsild.yaml').read_text())
    entities = [s for name, s in views.items() if name and 'entities' in name]
    assert entities, 'no entities view generated'
    for statement in entities:
        assert '`offset`' not in statement.split('FROM (')[0]
        assert _order_by(statement) == 'ts DESC, `offset` DESC'
    sqlite = (tmp_path / 'ngsild.sqlite').read_text()
    view = sqlite.split('CREATE VIEW `entities_view` AS')[1].split(';')[0]
    assert _order_by(view) == 'ts DESC, rowid DESC'


def test_the_event_time_is_not_exposed_by_the_view():
    """It is the ordering key, not part of the view's schema: projecting it
    would carry a time attribute into the downstream joins."""
    header = _attributes_view().split('FROM (')[0]
    assert '`eventTime`' not in header
    assert '`offset`' not in header
