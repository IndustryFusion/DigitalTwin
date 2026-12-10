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

"""The model target's ownership record: which entities the deployer created.

One ConfigMap, `kms-model-deployment`, names the package (`data`), and holds
the owned and pending ids gzip-compressed (`binaryData`). Ids are text and
compress well; still, a ConfigMap holds at most 1 MiB, so above `part_limit`
bytes of compressed ids they are split over `kms-model-deployment-1..n`, which
the main map counts in `data.parts`.

`configmaps` is anything with get(name) -> {'data', 'binaryData'} | None,
put(name, data, binary) and delete(name): the Kubernetes client in the Job, an
in-memory fake in the tests.
"""

import base64
import gzip
from dataclasses import dataclass, field

NAME = 'kms-model-deployment'
PART_LIMIT = 900 * 1024


@dataclass
class State:
    package: dict = field(default_factory=dict)       # name, version, digest
    owned: set = field(default_factory=set)
    pending: set = field(default_factory=set)
    deployed_at: str = ''
    requested_by: str = ''


def _pack(ids):
    raw = '\n'.join(sorted(ids)).encode('utf-8')
    return base64.b64encode(gzip.compress(raw, mtime=0)).decode('ascii')


def _unpack(text):
    if not text:
        return set()
    raw = gzip.decompress(base64.b64decode(text)).decode('utf-8')
    return set(raw.split('\n')) if raw else set()


def _chunks(ids, limit):
    """Split sorted ids into groups whose packed form stays under `limit`."""
    ordered = sorted(ids)
    if len(_pack(ordered)) <= limit:
        return [ordered]
    middle = len(ordered) // 2
    return _chunks(ordered[:middle], limit) + _chunks(ordered[middle:], limit)


class Record:
    def __init__(self, configmaps, name=NAME, part_limit=PART_LIMIT):
        self.configmaps = configmaps
        self.name = name
        self.part_limit = part_limit

    def _parts(self, main):
        return int((main or {}).get('data', {}).get('parts', '0') or 0)

    def load(self):
        main = self.configmaps.get(self.name)
        if main is None:
            return None
        data, binary = main.get('data') or {}, main.get('binaryData') or {}
        owned = _unpack(binary.get('owned', ''))
        for index in range(1, self._parts(main) + 1):
            part = self.configmaps.get(f'{self.name}-{index}') or {}
            owned |= _unpack((part.get('binaryData') or {}).get('owned', ''))
        package = {k[len('package.'):]: v for k, v in data.items() if k.startswith('package.')}
        return State(package=package, owned=owned,
                     pending=_unpack(binary.get('pending', '')),
                     deployed_at=data.get('deployedAt', ''),
                     requested_by=data.get('requestedBy', ''))

    def save(self, state):
        old_parts = self._parts(self.configmaps.get(self.name))
        chunks = _chunks(state.owned, self.part_limit)
        data = {f'package.{k}': str(v) for k, v in state.package.items()}
        data.update({'deployedAt': state.deployed_at, 'requestedBy': state.requested_by})
        binary = {'pending': _pack(state.pending)}
        if len(chunks) == 1:
            binary['owned'] = _pack(chunks[0])
            parts = 0
        else:
            parts = len(chunks)
            for index, chunk in enumerate(chunks, 1):
                self.configmaps.put(f'{self.name}-{index}', {'part': str(index)},
                                    {'owned': _pack(chunk)})
        data['parts'] = str(parts)
        # the main map last: it is what says how many parts count
        self.configmaps.put(self.name, data, binary)
        for index in range(parts + 1, old_parts + 1):
            self.configmaps.delete(f'{self.name}-{index}')

    def delete(self):
        parts = self._parts(self.configmaps.get(self.name))
        self.configmaps.delete(self.name)
        for index in range(1, parts + 1):
            self.configmaps.delete(f'{self.name}-{index}')
