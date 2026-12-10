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

"""The ownership record of the model target."""

from kms_deployer.record import NAME, Record, State


def test_no_record(configmaps):
    assert Record(configmaps).load() is None


def test_round_trip(configmaps):
    state = State(package={'name': 'p', 'version': '1.0.0', 'digest': 'sha256:ab'},
                  owned={'urn:a', 'urn:b'}, pending={'urn:c'},
                  deployed_at='2026-12-07T10:00:00Z', requested_by='alice')
    Record(configmaps).save(state)

    loaded = Record(configmaps).load()

    assert loaded == state
    assert configmaps.get(NAME)['data']['package.digest'] == 'sha256:ab'


def test_the_ids_are_compressed(configmaps):
    owned = {f'urn:ngsi-ld:Machine:{i:06d}' for i in range(2000)}
    Record(configmaps).save(State(package={'name': 'p'}, owned=owned))

    stored = configmaps.get(NAME)
    assert sum(len(v) for v in stored['binaryData'].values()) < len(''.join(owned)) / 3
    assert Record(configmaps).load().owned == owned


def test_a_large_record_is_split(configmaps):
    owned = {f'urn:x:{i}:{i * 7919 % 100003}' for i in range(30000)}
    record = Record(configmaps, part_limit=20000)
    record.save(State(package={'name': 'p'}, owned=owned))

    assert int(configmaps.get(NAME)['data']['parts']) > 1
    assert f'{NAME}-1' in configmaps.maps
    assert Record(configmaps, part_limit=20000).load().owned == owned


def test_a_smaller_record_removes_old_parts(configmaps):
    record = Record(configmaps, part_limit=20000)
    record.save(State(package={'name': 'p'}, owned={f'urn:x:{i}:{i * 31}' for i in range(30000)}))
    record.save(State(package={'name': 'p'}, owned={'urn:a'}))

    assert sorted(configmaps.maps) == [NAME]
    assert record.load().owned == {'urn:a'}


def test_delete_removes_every_part(configmaps):
    record = Record(configmaps, part_limit=20000)
    record.save(State(package={'name': 'p'}, owned={f'urn:x:{i}:{i * 31}' for i in range(30000)}))
    record.delete()

    assert configmaps.maps == {}
