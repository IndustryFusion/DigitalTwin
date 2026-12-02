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
The time horizon of the aggregates over attribute history.

An aggregating rule (GROUP BY) reads the append-only `attributes` table: every
version an attribute ever had. Without a bound the joins below the aggregate
would keep all of them. So each attribute instance (`id`) it reads is cut to
a window before the joins: the versions whose time is newer than the
instance's newest time minus the horizon, at most the newest `versions` of
them. The time of a version is its observedAt, else its write time ts. The
anchor is the instance's newest observation, never the wall clock: an
instance without new versions keeps its window.

The aggregates stay the standard ones (COUNT, SUM, MIN, MAX, AVG): when a
version leaves the window, Flink retracts it (window: a top-N Rank per
instance, joined with the instance's newest time) and the aggregate counts it
out. SQLite, the oracle of the tests, keeps the same versions of each
instance with window functions before it aggregates.

The horizon of a rule: ifa:horizon on the rule node (the object of sh:rule),
else on its node shape, else the default (helm/common.yaml
flink.aggregateHorizon, or create_sql_checks_from_shacl.py
--aggregate-horizon; PT24H when neither says). There is one window per
(attribute, horizon) pair: a rule reads the window of its own horizon, so two
rules with different horizons over one attribute count different versions,
and rules with the same horizon over one attribute share its window (the same
SQL, which Flink plans once).

The anchor is the newest version of the instance, whatever the query does
with it: a version a FILTER drops still anchors the window and cuts the older
versions.

The cap (`versions`) defaults to `auto`: table.exec.mini-batch.size / 10 of
the statementset (configs.MINI_BATCH_SIZE), at least 1. A new version moves
the anchor and re-emits the whole window of its instance, as a retraction of
its rows joined with the old anchor and an insertion of them with the new
one: about 2 x cap rows per window, which all its readers share. They must
fit into one mini-batch, so the retract/insert pairs of the unchanged versions
cancel there before the joins and the aggregate.
"""
import os
import re
import sys

import rdflib

import lib.configs as configs

IFA = rdflib.Namespace('https://industry-fusion.com/aggregators/v0.9/')
HORIZON = IFA['horizon']
FALLBACK = 'PT24H'
FALLBACK_VERSIONS = 'auto'
# the cap is the mini-batch size divided by this (configs.MINI_BATCH_SIZE, lib/utils.py create_statementmap)
AUTO_DIVISOR = 10
COMMON_YAML = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../helm/common.yaml')

DURATION = re.compile(r'P(?:(?P<w>\d+(?:\.\d+)?)W)?(?:(?P<d>\d+(?:\.\d+)?)D)?'
                      r'(?:T(?:(?P<h>\d+(?:\.\d+)?)H)?(?:(?P<m>\d+(?:\.\d+)?)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?')
UNIT_MS = {'w': 7 * 86400000, 'd': 86400000, 'h': 3600000, 'm': 60000, 's': 1000}


class HorizonError(ValueError):
    pass


def milliseconds(text):
    """An xsd:duration of days, hours, minutes and seconds (PT1H, P1D, P1DT12H, PT90S) as milliseconds.
    Years and months have no fixed length and are refused."""
    text = str(text).strip()
    found = DURATION.fullmatch(text)
    if not found or text in ('P', 'PT') or text.endswith('T'):
        raise HorizonError(f'the horizon {text!r} is no xsd:duration of weeks, days, hours, minutes and seconds '
                           '(e.g. PT1H, P1D); years and months have no fixed length')
    total = int(round(sum(float(value) * UNIT_MS[unit] for unit, value in found.groupdict().items() if value)))
    if total <= 0:
        # PT0.0001S is 0 ms, as nothing
        raise HorizonError(f'the horizon {text!r} must be at least a millisecond')
    return total


def auto_versions():
    """The cap `auto`: the mini-batch size of the statementset / 10, rounded down, at least 1."""
    return max(1, int(configs.MINI_BATCH_SIZE) // AUTO_DIVISOR)


def count(text, setting=None):
    """The number of versions of a window: a positive integer, or auto (auto_versions). setting: where the
    text was given, named by the error."""
    if str(text).strip().lower() == 'auto':
        return auto_versions()
    try:
        number = int(str(text).strip())
    except ValueError:
        number = 0
    if number <= 0:
        raise HorizonError(f'{setting + ": " if setting else ""}the versions of a window {text!r} must be a '
                           'positive integer or auto')
    return number


def configured(key, fallback):
    """flink.<key> of helm/common.yaml, read when generating as kafkaBridge.hashlength is."""
    try:
        import ruamel.yaml
        with open(COMMON_YAML) as file:
            value = ruamel.yaml.YAML().load(file)['flink'].get(key)
        if value is not None:
            return str(value)
    except Exception:
        pass
    return str(fallback)


# Read, not checked, when the module is loaded: every tool that imports the
# compiler (SemForge's lib.query_check) would fail on a wrong value. They are
# checked where they are used, and the error names the setting.
HORIZON_SETTING = 'flink.aggregateHorizon of helm/common.yaml'
VERSIONS_SETTING = 'flink.aggregateVersions of helm/common.yaml'
default = configured('aggregateHorizon', FALLBACK)
default_setting = HORIZON_SETTING
# the cap, None until cap() reads flink.aggregateVersions
versions = None
# the attributes a window was written for, for the warning about the cap
windowed = set()


def set_default(text, setting='--aggregate-horizon'):
    """--aggregate-horizon of create_sql_checks_from_shacl.py"""
    global default, default_setting
    _named(milliseconds, text, setting)
    default, default_setting = str(text), setting


def set_versions(text, setting='--aggregate-versions'):
    """--aggregate-versions of create_sql_checks_from_shacl.py"""
    global versions
    versions = count(text, setting)


def default_ms():
    return _named(milliseconds, default, default_setting)


def cap():
    """The cap of the windows: --aggregate-versions, else flink.aggregateVersions, read on first use."""
    global versions
    if versions is None:
        versions = count(configured('aggregateVersions', FALLBACK_VERSIONS), VERSIONS_SETTING)
    return versions


def check():
    """Both settings, as the build starts: a wrong one stops it with an error naming the setting."""
    default_ms()
    cap()


def _named(function, text, setting):
    try:
        return function(text)
    except HorizonError as error:
        raise HorizonError(f'{setting}: {error}') from None


def warning():
    """What the build says about the cap, once a window was written; None otherwise."""
    if not windowed:
        return None
    names = {name for name, _ in windowed}
    attributes = f'{len(names - {None})} attributes' + (' and every attribute of a variable predicate'
                                                        if None in names else '')
    # The cap shortens the horizon of an attribute that changes faster than
    # horizon / cap: its window then holds only its newest versions.
    shortened = '; '.join(f'horizon {_seconds(ms)} holds fully only if it changes at most once per '
                          f'{_seconds(ms / cap())}'
                          for ms in sorted({ms for _, ms in windowed}))
    return (f'WARNING: the aggregates over attribute history count at most the newest {cap()} versions of an '
            f'attribute instance within the horizon ({attributes} read so). An attribute that changes '
            f'faster loses its older versions before the horizon ends: {shortened}. Set the cap with '
            'flink.aggregateVersions in helm/common.yaml (or --aggregate-versions, make AGGREGATE_VERSIONS=...); '
            f'auto = table.exec.mini-batch.size / {AUTO_DIVISOR} = {auto_versions()}. A version re-emits about '
            '2 x cap rows per window, which must fit into one mini-batch.')


def _seconds(ms):
    """A duration in ms as the largest whole unit that fits: 864000 -> '14.4 min', 86400000 -> '24 h'."""
    s = ms / 1000
    for unit, size in (('h', 3600), ('min', 60)):
        if s >= size:
            return f'{s / size:g} {unit}'
    return f'{s:g} s'


def warn(stream=sys.stderr):
    text = warning()
    if text:
        print(text, file=stream)


def of_rule(graph, rule, shape):
    """The horizon of one rule in ms: on the rule node, else on the shape, else the default."""
    for node in (rule, shape):
        if node is None:
            continue
        values = set(graph.objects(node, HORIZON))
        if len(values) > 1:
            raise HorizonError(f'{node} has {len(values)} values of ifa:horizon')
        if values:
            return milliseconds(next(iter(values)))
    return default_ms()


# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------

# The columns of the attributes table a window carries: all but two, deliberately.
# - `offset` (BIGINT METADATA VIRTUAL) is the Kafka offset, read by attributes_view's ORDER BY and by the window's
#   Rank as their last tie-break. Of equal times the window keeps the later arrival: the higher offset of the
#   instance's one key in one partition, as rowid is in the SQLite oracle, which has no offset column. No query
#   reads it, so the window does not carry it.
# - `eventTime` is computed, COALESCE(observedAt, ts); the window computes the same from the two columns.
# tests/test_horizon.py checks this list against the chart's attributes table.
ATTRIBUTE_COLUMNS = ('id', 'parentId', 'entityId', 'name', 'nodeType', 'valueType', 'type', 'attributeValue',
                     'datasetId', 'unitCode', 'lang', 'deleted', 'synced', 'observedAt', 'ts')
NOT_IN_WINDOW = ('offset', 'eventTime')


def sqlite_ms(expression):
    """Epoch ms of a time text (ISO 8601 or SQL form) in SQLite, exact to the ms."""
    return f"CAST(ROUND((julianday({expression}) - 2440587.5) * 86400000) AS INTEGER)"


def horizon_case(horizons, column='`name`', literal=str):
    """{name: ms} as the horizon of a row of attributes by its name, each written by literal"""
    if len(set(horizons.values())) == 1:
        return literal(next(iter(horizons.values())))
    cases = ' '.join(f"WHEN '{name}' THEN {literal(ms)}" for name, ms in sorted(horizons.items()))
    return f'CASE {column} {cases} END'


def flink_interval(ms):
    """ms as a Flink day-time interval literal (DAY(3) holds up to 999 days; a longer horizon is a sum)"""
    parts = []
    while True:
        chunk = min(ms, 999 * 86400000)
        days, rest = divmod(chunk, 86400000)
        hours, rest = divmod(rest, 3600000)
        minutes, rest = divmod(rest, 60000)
        seconds, millis = divmod(rest, 1000)
        parts.append(f"INTERVAL '{days} {hours:02}:{minutes:02}:{seconds:02}.{millis:03}' DAY(3) TO SECOND(3)")
        ms -= chunk
        if ms <= 0:
            return ' + '.join(parts) if len(parts) == 1 else '(' + ' + '.join(parts) + ')'


# how the join of a Flink window (versions with their anchor) appears in the SQL
WINDOW_JOIN = r'\) AS hzw JOIN \('


def window(horizons, sqlite):
    """
    The history of the attributes named in horizons ({name: ms}; {None: ms}
    for every attribute, as a variable predicate reads them), each
    instance cut to the versions newer than its own newest time minus the
    horizon, at most the newest `versions`, with the columns of the
    attributes table (ATTRIBUTE_COLUMNS). The time of a version is
    observedAt, else ts.

    Both dialects compute the same cut: per instance (`id`) the anchor is the
    newest time, a rank orders the versions by time, newest first, and of
    equal times the later arrival first (SQLite: rowid; Flink: the Kafka
    `offset`, one instance being one key in one partition), and a version is
    kept if its rank is within the cap and its time is after the anchor minus
    the horizon (or it has no time at all).

    In Flink the window is a top-N Rank (the newest `versions` per instance,
    a late version that does not make it is dropped), a MAX per instance (the
    anchor, a high-water mark of the append-only history) and a join of the
    two on `id`. None of it is correlated, so every reader of one window SQL
    shares one copy of it in the job (subplan reuse): the ladder reads its
    history facts in several places, and an UNNEST of an array would give each
    of them a correlation of its own, and so a copy of the facts and of the
    joins above them.
    """
    windowed.update(horizons.items())
    if None in horizons:
        # a variable predicate: every attribute, each instance cut alike
        if len(horizons) != 1:
            raise ValueError('the window of every attribute has one horizon')
        names = ''
    else:
        names = 'WHERE `name` IN (' + ', '.join(f"'{name}'" for name in sorted(horizons)) + ')'
    columns = ', '.join(f'`{c}`' for c in ATTRIBUTE_COLUMNS)
    if sqlite:
        return (f"SELECT {columns} FROM (SELECT *, MAX(hz_t) OVER (PARTITION BY `id`) AS hz_anchor, "
                f"ROW_NUMBER() OVER (PARTITION BY `id` ORDER BY hz_t DESC, hz_rowid DESC) AS hz_n "
                f"FROM (SELECT *, rowid AS hz_rowid, {sqlite_ms('COALESCE(`observedAt`, `ts`)')} AS hz_t "
                f"FROM attributes{' ' if names else ''}{names})) "
                f"WHERE (hz_t IS NULL OR hz_t > hz_anchor - {horizon_case(horizons)}) AND hz_n <= {cap()}")
    return (f"SELECT {columns} FROM (SELECT {columns}, hz_t FROM (SELECT {columns}, hz_t, "
            f"ROW_NUMBER() OVER (PARTITION BY `id` ORDER BY hz_t DESC NULLS LAST, `offset` DESC) AS hz_n "
            f"FROM (SELECT {columns}, `offset`, COALESCE(`observedAt`, `ts`) AS hz_t FROM attributes"
            f"{' ' if names else ''}{names})) WHERE hz_n <= {cap()}) AS hzw "
            f"JOIN (SELECT `id` AS hz_id, MAX(COALESCE(`observedAt`, `ts`)) AS hz_anchor FROM attributes "
            f"{names}{' ' if names else ''}GROUP BY `id`) AS hza ON hzw.`id` = hza.hz_id "
            f"WHERE hzw.hz_t IS NULL OR hzw.hz_t > hza.hz_anchor - "
            f"{horizon_case(horizons, '`name`', flink_interval)}")
