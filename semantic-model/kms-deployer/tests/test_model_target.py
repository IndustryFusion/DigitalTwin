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

"""kms-deployer/model-deployment: replace, undeploy, dry run and the safeguard."""

import pytest

from kms_deployer.model_target import NothingDeployed, deploy, undeploy
from kms_deployer.record import Record, State
from conftest import FakeBroker, entity, prop

PKG_A = {'name': 'a', 'version': '1.0.0', 'digest': 'sha256:aa'}
PKG_B = {'name': 'b', 'version': '2.0.0', 'digest': 'sha256:bb'}
STATE = 'https://example.org/ex/hasState'
DEVICE_ATTR = 'https://example.org/ex/temperature'


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)


def model(*ids, value='v'):
    return [entity(i, **{STATE: prop(value)}) for i in ids]


def owned(configmaps):
    state = Record(configmaps).load()
    return None if state is None else state.owned


def test_first_deploy_creates_and_records(broker, configmaps):
    counts = deploy(model('urn:a', 'urn:b'), PKG_A, Record(configmaps), broker, log=Log())

    assert counts == {'create': 2, 'update': 0, 'updateForeign': 0, 'delete': 0, 'unconfirmed': 0}
    assert set(broker.entities) == {'urn:a', 'urn:b'}
    assert owned(configmaps) == {'urn:a', 'urn:b'}
    assert Record(configmaps).load().package == PKG_A


def test_a_devices_entity_in_the_model(configmaps):
    """Scenario: A device's entity in the model."""
    broker = FakeBroker([entity('urn:d', **{DEVICE_ATTR: prop(21)})])

    counts = deploy(model('urn:d', value='modelled'), PKG_A, Record(configmaps), broker, log=Log())

    assert counts['updateForeign'] == 1
    assert broker.entities['urn:d'][STATE]['value'] == 'modelled'
    assert broker.entities['urn:d'][DEVICE_ATTR]['value'] == 21
    assert owned(configmaps) == set()


def test_a_smaller_model(broker, configmaps):
    """Scenario: A smaller model."""
    deploy(model('urn:a', 'urn:b', 'urn:c'), PKG_A, Record(configmaps), broker, log=Log())

    counts = deploy(model('urn:a', 'urn:b', value='new'), PKG_B, Record(configmaps), broker, log=Log())

    assert counts == {'create': 0, 'update': 2, 'updateForeign': 0, 'delete': 1, 'unconfirmed': 0}
    assert set(broker.entities) == {'urn:a', 'urn:b'}
    assert broker.entities['urn:a'][STATE]['value'] == 'new'
    assert owned(configmaps) == {'urn:a', 'urn:b'}
    assert Record(configmaps).load().package == PKG_B


def test_a_foreign_entity_left_out(configmaps):
    """Scenario: A foreign entity left out."""
    broker = FakeBroker([entity('urn:d', **{DEVICE_ATTR: prop(21)})])
    deploy(model('urn:a', 'urn:d'), PKG_A, Record(configmaps), broker, log=Log())

    deploy(model('urn:a'), PKG_B, Record(configmaps), broker, log=Log())

    assert 'urn:d' in broker.entities
    assert broker.entities['urn:d'][DEVICE_ATTR]['value'] == 21


def test_attributes_devices_write(broker, configmaps):
    """Scenario: Attributes devices write."""
    deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())
    broker.entities['urn:a'][DEVICE_ATTR] = prop(30)

    deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())

    assert broker.entities['urn:a'][DEVICE_ATTR]['value'] == 30


def test_undeploy(configmaps):
    """Scenario: Undeploy."""
    broker = FakeBroker([entity('urn:d', **{DEVICE_ATTR: prop(21)})])
    deploy(model('urn:a', 'urn:b', 'urn:d'), PKG_A, Record(configmaps), broker, log=Log())
    device_entity = dict(broker.entities['urn:d'])

    counts = undeploy(Record(configmaps), broker, log=Log())

    assert counts['delete'] == 2
    assert set(broker.entities) == {'urn:d'}
    assert broker.entities['urn:d'] == device_entity
    assert Record(configmaps).load() is None


def test_undeploy_without_a_record(broker, configmaps):
    """Scenario: Nothing to undeploy (contracts/kms-deployer)."""
    with pytest.raises(NothingDeployed):
        undeploy(Record(configmaps), broker, log=Log())


def test_dry_run_before_a_replace(configmaps):
    """Scenario: Before a replace."""
    broker = FakeBroker([entity('urn:d', **{DEVICE_ATTR: prop(21)})])
    deploy(model('urn:a', 'urn:b', 'urn:c'), PKG_A, Record(configmaps), broker, log=Log())
    before_entities = dict(broker.entities)
    before_record = Record(configmaps).load()
    log = Log()

    counts = deploy(model('urn:a', 'urn:d', 'urn:e'), PKG_B, Record(configmaps), broker,
                    dry_run=True, log=log)

    assert counts == {'create': 1, 'update': 1, 'updateForeign': 1, 'delete': 2, 'unconfirmed': 0}
    assert broker.entities == before_entities
    assert Record(configmaps).load() == before_record
    text = '\n'.join(log.lines)
    for line in ('create urn:e', 'update urn:a', 'updateForeign urn:d', 'delete urn:b', 'delete urn:c'):
        assert line in text


def test_dry_run_before_an_undeploy(broker, configmaps):
    """Scenario: Before an undeploy."""
    deploy(model('urn:a', 'urn:b', 'urn:c'), PKG_A, Record(configmaps), broker, log=Log())
    before = dict(broker.entities)

    counts = undeploy(Record(configmaps), broker, dry_run=True, log=Log())

    assert counts['delete'] == 3
    assert broker.entities == before
    assert owned(configmaps) == {'urn:a', 'urn:b', 'urn:c'}


def test_killed_after_creating(broker, configmaps):
    """Scenario: Killed after creating."""
    deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())
    broker.crash_after_create = True
    with pytest.raises(KeyboardInterrupt):
        deploy(model('urn:a', 'urn:x', 'urn:y'), PKG_B, Record(configmaps), broker, log=Log())
    broker.crash_after_create = False

    counts = deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())

    assert {'urn:x', 'urn:y'} <= set(broker.entities)
    assert counts['unconfirmed'] == 2
    assert owned(configmaps) == {'urn:a'}
    # and never later either
    deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())
    undeploy(Record(configmaps), broker, log=Log())
    assert {'urn:x', 'urn:y'} <= set(broker.entities)


def test_unconfirmed_in_the_model_is_updated(broker, configmaps):
    Record(configmaps).save(State(package=PKG_A, owned=set(), pending={'urn:x'}))
    broker.entities['urn:x'] = entity('urn:x')

    counts = deploy(model('urn:x', value='m'), PKG_A, Record(configmaps), broker, log=Log())

    assert counts['unconfirmed'] == 1 and counts['updateForeign'] == 1
    assert broker.entities['urn:x'][STATE]['value'] == 'm'
    assert owned(configmaps) == set()


def test_a_create_that_fails_is_not_owned(broker, configmaps):
    broker.fail_create = {'urn:b'}

    deploy(model('urn:a', 'urn:b'), PKG_A, Record(configmaps), broker, log=Log())

    assert owned(configmaps) == {'urn:a'}


def test_an_owned_entity_already_gone_leaves_the_record(broker, configmaps):
    deploy(model('urn:a', 'urn:b'), PKG_A, Record(configmaps), broker, log=Log())
    del broker.entities['urn:b']

    counts = deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log())

    assert counts['delete'] == 0
    assert owned(configmaps) == {'urn:a'}


def test_the_record_names_who_and_when(broker, configmaps):
    deploy(model('urn:a'), PKG_A, Record(configmaps), broker, log=Log(), requested_by='alice')

    state = Record(configmaps).load()
    assert state.requested_by == 'alice' and state.deployed_at.endswith('Z')
