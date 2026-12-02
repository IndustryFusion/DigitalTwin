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
"""tools/inject_attributes.py, the record source of the throughput smoke test."""
import importlib.util
import io
import json
import pathlib

import pytest

_SPEC = importlib.util.spec_from_file_location(
    'inject_attributes', pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'inject_attributes.py')
inject = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(inject)

ATTRIBUTE = 'https://example.org/hasRange'
TYPE = 'https://example.org/Machine'


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.slept += seconds


def test_attribute_record_is_what_the_bridge_writes():
    record = inject.attribute_record('urn:x:', 3, ATTRIBUTE, 150)
    assert record == {'id': f'urn:x:3\\{ATTRIBUTE}\\@none', 'entityId': 'urn:x:3', 'name': ATTRIBUTE,
                      'nodeType': '@value', 'valueType': 'http://www.w3.org/2001/XMLSchema#integer',
                      'type': 'https://uri.etsi.org/ngsi-ld/Property', 'attributeValue': '150',
                      'datasetId': '@none', 'deleted': False, 'synced': True}
    # one backslash in the key, escaped once in JSON, as the e2e suite writes it
    assert '"urn:x:3\\\\https://example.org/hasRange\\\\@none"' in json.dumps(record)


def test_every_round_changes_every_value_within_the_range():
    values = [inject.attribute_value(n, 4, 100, 3) for n in range(16)]
    assert values == [100] * 4 + [101] * 4 + [102] * 4 + [100] * 4


def test_attributes_are_paced_at_the_rate():
    out, fake = io.StringIO(), FakeClock()
    args = inject.parse_args(['attributes', '--prefix', 'urn:x:', '--count', '7', '--attribute', ATTRIBUTE,
                              '--rate', '400', '--duration', '2'])
    sent, elapsed = inject.inject_attributes(args, out, clock=fake.clock, sleep=fake.sleep)
    lines = out.getvalue().splitlines()
    assert sent == len(lines) == 800
    assert elapsed == pytest.approx(2.0)
    records = [json.loads(line) for line in lines]
    assert {r['entityId'] for r in records} == {f'urn:x:{n}' for n in range(7)}
    assert all(100 <= int(r['attributeValue']) < 900 for r in records)


def test_entities_and_deleted_entities():
    out, err = io.StringIO(), io.StringIO()
    assert inject.main(['entities', '--prefix', 'urn:x:', '--count', '3', '--type', TYPE], out, err) == 0
    assert [json.loads(line) for line in out.getvalue().splitlines()] == [
        {'id': f'urn:x:{n}', 'type': TYPE, 'deleted': False} for n in range(3)]
    out = io.StringIO()
    inject.main(['deleted-entities', '--prefix', 'urn:x:', '--count', '2', '--type', TYPE], out, err)
    assert all(json.loads(line)['deleted'] for line in out.getvalue().splitlines())
    assert 'entities: 3 records' in err.getvalue()


def test_main_attributes_reports_the_rate(monkeypatch):
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(inject.time, 'sleep', lambda s: None)
    assert inject.main(['attributes', '--prefix', 'urn:x:', '--attribute', ATTRIBUTE,
                        '--rate', '50', '--duration', '0.2'], out, err) == 0
    assert len(out.getvalue().splitlines()) == 10
    assert err.getvalue().startswith('attributes: 10 records in ')


@pytest.mark.parametrize('argv', [
    ['entities', '--prefix', 'urn:x:'],
    ['attributes', '--prefix', 'urn:x:'],
    ['attributes', '--prefix', 'urn:x:', '--attribute', ATTRIBUTE, '--rate', '0'],
])
def test_bad_arguments_are_refused(argv):
    with pytest.raises(SystemExit):
        inject.parse_args(argv)
