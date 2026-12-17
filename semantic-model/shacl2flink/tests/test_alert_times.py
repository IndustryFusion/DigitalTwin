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
"""The evaluation of the e2e test that times an alert, tests/bats/test-shacl-flink-alert-timing/alert_times.py."""
import importlib.util
import json
from pathlib import Path

import pytest

PATH = Path(__file__).parent / 'bats' / 'test-shacl-flink-alert-timing' / 'alert_times.py'
SPEC = importlib.util.spec_from_file_location('alert_times', PATH)
times = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(times)
ME, EVENT = 'urn:m:1', 'XoneConstraintComponent'
KEY = json.dumps({'resource': ME, 'event': EVENT + '(x)'})
START = 1_797_000_000_000


def record(folder, delays, other=True):
    """Two changes 10 s apart, a raise and a clear; delays: {hop: ms after the message}."""
    lines = {hop: [] for hop in times.HOPS}
    history = []
    for number, raised in enumerate((True, False)):
        at = START + 10_000 * number
        severity = 'warning' if raised else 'ok'
        lines['attributes'].append(f'{at + delays["attributes"]}\t{ME}\t' + json.dumps({'entityId': ME}))
        value = json.dumps({'severity': severity, 'resource': ME, 'event': EVENT + '(x)'})
        # a clear reaches iff.alerts.bulk as a record without a value
        lines['bulk'].append(f'{at + delays["bulk"]}\t{KEY}\t' + (value if raised else 'NULL'))
        lines['alerts'].append(f'{at + delays["alerts"]}\t{KEY}\t{value}')
        when = times.datetime.fromtimestamp((at + delays['alerta']) / 1000, times.timezone.utc)
        history.append({'resource': ME, 'event': EVENT + '(x)', 'severity': severity,
                        'updateTime': when.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'})
        if other:
            # what isn't this alert: another entity, the heartbeat, the opposite state
            lines['bulk'].insert(0, f'{at + 1}\t{json.dumps({"resource": "urn:m:2", "event": EVENT})}\t{value}')
            lines['bulk'].insert(0, f'{at + 1}\theartbeat\tflush')
            lines['alerts'].insert(0, f'{at + 1}\t{KEY}\t' + json.dumps(
                {'severity': 'ok' if raised else 'warning', 'resource': ME, 'event': EVENT}))
    for hop in ('attributes', 'bulk', 'alerts'):
        (folder / hop).write_text('\n'.join(lines[hop]) + '\n')
    (folder / 'alerta').write_text(json.dumps({'history': history}))
    (folder / 'sent').write_text(f'{START} 1\n{START + 10_000} 0\n')


def run(folder, limit, capsys):
    status = times.main([str(folder), ME, EVENT, '--limit', str(limit)])
    return status, capsys.readouterr().out


def test_every_change_and_hop_is_printed(tmp_path, capsys):
    record(tmp_path, {'attributes': 5, 'bulk': 155, 'alerts': 660, 'alerta': 680})
    status, said = run(tmp_path, 2000, capsys)
    assert status == 0, said
    rows = [line.split() for line in said.splitlines()]
    assert ['raise', '5', '155', '660', '680'] in rows and ['clear', '5', '155', '660', '680'] in rows
    assert ['median', '5', '155', '660', '680'] in rows and ['per', 'hop', '5', '150', '505', '20'] in rows


def test_above_the_limit_it_fails_and_the_hop_shows(tmp_path, capsys):
    """The medians of a k3d cluster before #1234: Core Services waited for a heartbeat."""
    record(tmp_path, {'attributes': 5, 'bulk': 1035, 'alerts': 3773, 'alerta': 3796})
    status, said = run(tmp_path, 2000, capsys)
    assert status == 1
    assert 'the median until Alerta is 3796 ms, the limit 2000 ms' in said
    assert ['per', 'hop', '5', '1030', '2738', '23'] in [line.split() for line in said.splitlines()]


@pytest.mark.parametrize('hop', times.HOPS)
def test_a_change_that_is_lost_fails_whatever_the_others_took(tmp_path, capsys, hop):
    record(tmp_path, {'attributes': 5, 'bulk': 155, 'alerts': 660, 'alerta': 680}, other=False)
    path = tmp_path / hop
    if hop == 'alerta':
        path.write_text(json.dumps({'history': json.loads(path.read_text())['history'][:1]}))
    else:
        path.write_text(path.read_text().splitlines()[0] + '\n')
    status, said = run(tmp_path, 2000, capsys)
    assert status == 1 and '1 of 2 changes did not arrive' in said and '-' in said


def test_nothing_at_all_fails(tmp_path, capsys):
    record(tmp_path, {'attributes': 5, 'bulk': 155, 'alerts': 660, 'alerta': 680})
    (tmp_path / 'bulk').write_text('')
    status, said = run(tmp_path, 2000, capsys)
    assert status == 1 and 'no change arrived at every hop' in said
