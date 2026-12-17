#!/usr/bin/env python3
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
"""Where the time of an alert goes: from the device's message to Alerta, hop by hop.

Reads what test-shacl-flink-alert-timing recorded in a folder: `sent`, one line
per change (ms, 1 for a violating value, 0 for a valid one); the records of
the topics `attributes`, `bulk` and `alerts` (timestamp, key, value, tab
separated, NULL for no value); `alerta`, the answer of /alerts/history. Prints
every change and the medians, and fails when an alert is missing or the median
of the whole way is above the limit."""
import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

HOPS = ('attributes', 'bulk', 'alerts', 'alerta')
CLEARED = ('ok', 'normal', 'cleared')


def records(path):
    """[(ms, key, value)]; a record without a value, and one that isn't JSON, has the value None."""
    found = []
    for line in path.read_text().splitlines():
        parts = line.split('\t', 2)
        if len(parts) == 3 and parts[0].isdigit():
            try:
                value = json.loads(parts[2])
            except ValueError:
                value = None
            found.append((int(parts[0]), parts[1], value if isinstance(value, dict) else None))
    return found


def millis(text):
    return int(datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=timezone.utc).timestamp() * 1000)


def resource_and_event(key):
    try:
        parsed = json.loads(key)
    except ValueError:
        parsed = None
    return (str(parsed.get('resource')), str(parsed.get('event'))) if isinstance(parsed, dict) else ('', '')


def arrivals(folder, resource, event):
    """{hop: [(ms, raised or None where the hop doesn't tell)]} of one alert of one resource, in time."""
    found = {hop: [] for hop in HOPS}
    for at, _, value in records(folder / 'attributes'):
        if value and value.get('entityId') == resource:
            found['attributes'].append((at, None))
    for at, key, value in records(folder / 'bulk'):
        whose, what = resource_and_event(key)
        if whose == resource and what.startswith(event):
            found['bulk'].append((at, value is not None and value.get('severity') not in CLEARED))
    for at, _, value in records(folder / 'alerts'):
        if value and value.get('resource') == resource and str(value.get('event')).startswith(event):
            found['alerts'].append((at, value.get('severity') not in CLEARED))
    for change in json.loads((folder / 'alerta').read_text()).get('history', []):
        if change.get('resource') == resource and str(change.get('event')).startswith(event):
            found['alerta'].append((millis(change['updateTime']), change.get('severity') not in CLEARED))
    return {hop: sorted(one, key=lambda a: a[0]) for hop, one in found.items()}


def changes(sent, found):
    """[{hop: ms after the message, None when nothing came before the next change}]."""
    rows = []
    for number, (at, raised) in enumerate(sent):
        end = sent[number + 1][0] if number + 1 < len(sent) else float('inf')
        rows.append({hop: next((when - at for when, state in found[hop]
                                if at <= when < end and state in (None, raised)), None) for hop in HOPS})
    return rows


def report(sent, rows, limit):
    """(lines, whether all is well)"""
    def line(label, values):
        return f'{label:8}' + ''.join(f'{value:>12}' for value in values)

    lines = ["ms after the device's message, when the change is in", line('change', HOPS)]
    for (_, raised), row in zip(sent, rows):
        lines.append(line('raise' if raised else 'clear', ['-' if row[hop] is None else row[hop] for hop in HOPS]))
    complete = [row for row in rows if None not in row.values()]
    missing = len(rows) - len(complete)
    if not complete:
        return lines + ['no change arrived at every hop'], False
    middle = {hop: statistics.median(row[hop] for row in complete) for hop in HOPS}
    lines.append(line('median', [round(middle[hop]) for hop in HOPS]))
    steps = {hop: statistics.median(row[hop] - (row[before] if before else 0) for row in complete)
             for before, hop in zip((None,) + HOPS, HOPS)}
    lines.append(line('per hop', [round(steps[hop]) for hop in HOPS]))
    well = middle['alerta'] <= limit and missing == 0
    if missing:
        lines.append(f'{missing} of {len(rows)} changes did not arrive at every hop before the next one')
    lines.append(f'the median until Alerta is {middle["alerta"]:.0f} ms, the limit {limit} ms')
    return lines, well


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('folder', type=Path)
    parser.add_argument('resource')
    parser.add_argument('event', help='what the event starts with')
    parser.add_argument('--limit', type=int, required=True, help='ms, for the median until Alerta')
    args = parser.parse_args(args)
    sent = [(int(at), raised == '1') for at, raised in
            (line.split() for line in (args.folder / 'sent').read_text().splitlines())]
    lines, well = report(sent, changes(sent, arrivals(args.folder, args.resource, args.event)), args.limit)
    print('\n'.join(lines))
    return 0 if well else 1


if __name__ == '__main__':
    sys.exit(main())
