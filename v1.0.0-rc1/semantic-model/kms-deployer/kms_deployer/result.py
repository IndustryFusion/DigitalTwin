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

"""The Job's result (contracts/kms-deployer).

One JSON object, written to the termination message, which Kubernetes cuts
at 4096 bytes without a word: so it holds counts and identities only, never a
list, and it is shortened here -- message first, then the package's name and
version, then who asked -- with `truncated: true`, rather than cut. The complete object is the
last line of the log.
"""

import json
from dataclasses import dataclass, field

CONTRACT = 1
LIMIT = 4096
PREFIX = 'kms-deployer result: '
EXIT = {'succeeded': 0, 'failed': 1, 'invalid': 2, 'rejected': 3, 'busy': 4, 'precondition': 5}


@dataclass
class Result:
    target: str = ''
    action: str = ''
    dry_run: bool = False
    outcome: str = 'failed'
    package: dict = field(default_factory=dict)
    requested_by: str = ''
    step: str = ''
    message: str = ''
    validation: dict = field(default_factory=dict)
    model: dict = field(default_factory=dict)
    lease: dict = field(default_factory=dict)
    prepared: object = None           # the prepared build (design 15): None = not asked
    prepare_message: object = None
    build: object = None

    def fail(self, step, message, outcome='failed'):
        self.outcome, self.step, self.message = outcome, step, str(message)

    @property
    def code(self):
        return EXIT[self.outcome]

    def as_dict(self, truncated=False):
        data = {'contract': CONTRACT, 'target': self.target, 'action': self.action,
                'dryRun': self.dry_run, 'outcome': self.outcome,
                'package': dict(self.package), 'requestedBy': self.requested_by,
                'step': self.step, 'message': self.message}
        if self.validation:
            data['validation'] = dict(self.validation)
        if self.model:
            data['model'] = dict(self.model)
        if self.lease:
            data['lease'] = dict(self.lease)
        if self.target == 'package':
            data.update(prepared=bool(self.prepared), prepareMessage=self.prepare_message,
                        build=self.build)
        elif self.prepared is not None:
            data['prepared'] = bool(self.prepared)
        data['truncated'] = truncated
        return data


def _size(data):
    return len(json.dumps(data, ensure_ascii=False).encode('utf-8'))


def _shorten(data, key_path, over):
    """Cut the string at key_path by enough characters to lose `over` bytes."""
    holder = data
    for key in key_path[:-1]:
        holder = holder.get(key, {})
    text = holder.get(key_path[-1], '')
    if not isinstance(text, str) or not text:
        return
    cut = text.encode('utf-8')[:max(0, len(text.encode('utf-8')) - over - 3)]
    holder[key_path[-1]] = cut.decode('utf-8', errors='ignore') + '…'


def fitted(result):
    data = result.as_dict()
    if _size(data) <= LIMIT:
        return data
    data = result.as_dict(truncated=True)
    for key_path in (('message',), ('prepareMessage',), ('package', 'name'), ('package', 'version'), ('requestedBy',),
                     ('step',)):
        over = _size(data) - LIMIT
        if over <= 0:
            break
        _shorten(data, key_path, over)
    return data


def write(result, path, out=print):
    complete = result.as_dict()
    data = fitted(result)
    try:
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(data, ensure_ascii=False))
    except OSError as exc:            # outside a pod there may be no such file
        out(f'kms-deployer: the termination message could not be written: {exc}')
    out(PREFIX + json.dumps(complete, ensure_ascii=False))
    return data
