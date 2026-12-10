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

"""Fixtures: small KMS packages written on the fly, and a fake broker."""

import json
import os

import pytest

from semforge.package.archive import pack

CORE = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld'
PUBLISHED = 'https://example.org/contexts/test/v1/context.jsonld'
TTL = '@prefix ex: <https://example.org/ex/> .\nex:a ex:b ex:c .\n'


def write_package(root, entities, name='pkg', version='1.0.0', published=None,
                  components=None):
    """A valid format-1 (or, with components, format-2) package at `root`."""
    os.makedirs(root, exist_ok=True)
    lines = [f'name: {name}', f'version: {version}',
             f'format: {2 if components else 1}']
    if published:
        lines += ['context:', '  local: context.jsonld', f'  published: {published}']
        with open(os.path.join(root, 'context.jsonld'), 'w') as handle:
            json.dump({'@context': [CORE, {'ex': 'https://example.org/ex/'}]}, handle)
    if components:
        lines.append('components:')
        for component in components:
            lines += [f'  - name: {component["name"]}',
                      f'    version: {component["version"]}',
                      f'    digest: {component["digest"]}',
                      f'    source: {component["source"]}']
    with open(os.path.join(root, 'kms.yaml'), 'w') as handle:
        handle.write('\n'.join(lines) + '\n')
    for role in ('knowledge.ttl', 'shacl.ttl'):
        with open(os.path.join(root, role), 'w') as handle:
            handle.write(TTL)
    with open(os.path.join(root, 'model-instance.jsonld'), 'w') as handle:
        json.dump(entities, handle)
    return root


def write_component(parent, name, entities):
    """Pack a format-1 package as a vendored component of the package at `parent`."""
    source_dir = os.path.join(os.path.dirname(parent), f'{name}-src')
    write_package(source_dir, entities, name=name)
    os.makedirs(os.path.join(parent, 'components'), exist_ok=True)
    relative = f'components/{name}-1.0.0.kms.zip'
    packed = pack(source_dir, os.path.join(parent, relative))
    return {'name': name, 'version': '1.0.0', 'digest': packed.digest, 'source': relative}


def entity(eid, etype='https://example.org/ex/Machine', **attributes):
    body = {'id': eid, 'type': etype}
    body.update(attributes)
    return body


def prop(value, observed=None, dataset=None):
    instance = {'type': 'Property', 'value': value}
    if observed:
        instance['observedAt'] = observed
    if dataset:
        instance['datasetId'] = dataset
    return instance


class FakeBroker:
    """The NGSI-LD operations the model target uses, in memory.

    `entities` maps id -> entity. `fail_create` names ids whose create fails,
    `crash_after_create` raises after the batch create succeeded, as a killed
    pod would stop."""

    def __init__(self, entities=None):
        self.entities = {e['id']: json.loads(json.dumps(e)) for e in (entities or [])}
        self.calls = []
        self.fail_create = set()
        self.crash_after_create = False

    def existing(self, ids):
        self.calls.append(('existing', sorted(ids)))
        return {i for i in ids if i in self.entities}

    def create(self, entities):
        self.calls.append(('create', [e['id'] for e in entities]))
        created = []
        for e in entities:
            if e['id'] in self.entities or e['id'] in self.fail_create:
                continue
            self.entities[e['id']] = json.loads(json.dumps(e))
            created.append(e['id'])
        if self.crash_after_create:
            raise KeyboardInterrupt('killed')
        return created

    def upsert_update(self, entities):
        self.calls.append(('upsert', [e['id'] for e in entities]))
        for e in entities:
            stored = self.entities.setdefault(e['id'], {})
            for key, value in e.items():
                if key != '@context':
                    stored[key] = value

    def delete(self, ids):
        self.calls.append(('delete', sorted(ids)))
        gone = []
        for i in ids:
            self.entities.pop(i, None)
            gone.append(i)
        return gone


class FakeConfigMaps:
    """ConfigMaps of one namespace, in memory: name -> {'data', 'binaryData'}."""

    def __init__(self):
        self.maps = {}

    def get(self, name):
        found = self.maps.get(name)
        return None if found is None else json.loads(json.dumps(found))

    def put(self, name, data=None, binary=None):
        self.maps[name] = {'data': dict(data or {}), 'binaryData': dict(binary or {})}

    def delete(self, name):
        self.maps.pop(name, None)


@pytest.fixture
def broker():
    return FakeBroker()


@pytest.fixture
def configmaps():
    return FakeConfigMaps()
