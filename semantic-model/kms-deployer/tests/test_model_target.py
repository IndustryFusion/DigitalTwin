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

"""kms-deployer/model-import: an idempotent upsert of the package's main model."""

import pytest

from kms_deployer.model_target import NoModel, import_model
from conftest import FakeBroker, entity, prop

STATE = 'https://example.org/ex/hasState'
DEVICE_ATTR = 'https://example.org/ex/temperature'


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)


def model(*ids, value='v'):
    return [entity(i, **{STATE: prop(value)}) for i in ids]


def test_a_first_import_creates(broker):
    counts = import_model(model('urn:a', 'urn:b'), broker, log=Log())

    assert counts == {'entities': 2, 'create': 2, 'update': 0}
    assert set(broker.entities) == {'urn:a', 'urn:b'}


def test_an_entity_a_device_wrote_keeps_its_other_attributes():
    """Scenario: Attributes devices write."""
    broker = FakeBroker([entity('urn:d', **{DEVICE_ATTR: prop(21)})])

    counts = import_model(model('urn:d', value='on'), broker, log=Log())

    assert counts == {'entities': 1, 'create': 0, 'update': 1}
    assert broker.entities['urn:d'][DEVICE_ATTR]['value'] == 21
    assert broker.entities['urn:d'][STATE]['value'] == 'on'


def test_importing_twice_gives_the_same_broker():
    """Scenario: Imported twice."""
    broker = FakeBroker()
    import_model(model('urn:a', 'urn:b'), broker, log=Log())
    first = dict(broker.entities)

    counts = import_model(model('urn:a', 'urn:b'), broker, log=Log())

    assert counts == {'entities': 2, 'create': 0, 'update': 2}
    assert broker.entities == first


def test_nothing_is_deleted():
    """Scenario: A smaller package."""
    broker = FakeBroker()
    import_model(model('urn:a', 'urn:b', 'urn:c'), broker, log=Log())

    import_model(model('urn:a', value='new'), broker, log=Log())

    assert set(broker.entities) == {'urn:a', 'urn:b', 'urn:c'}
    assert broker.entities['urn:a'][STATE]['value'] == 'new'
    assert [c[0] for c in broker.calls] == ['existing', 'upsert', 'existing', 'upsert']


def test_a_dry_run_changes_nothing_and_counts():
    """Scenario: Before an import."""
    broker = FakeBroker([entity('urn:a', **{STATE: prop('old')})])
    log = Log()

    counts = import_model(model('urn:a', 'urn:e'), broker, dry_run=True, log=log)

    assert counts == {'entities': 2, 'create': 1, 'update': 1}
    assert broker.entities == {'urn:a': entity('urn:a', **{STATE: prop('old')})}
    assert 'create urn:e' in log.lines and 'update urn:a' in log.lines


def test_entities_are_upserted_in_id_order(broker):
    import_model(model('urn:b', 'urn:a'), broker, log=Log())

    assert ('upsert', ['urn:a', 'urn:b']) in broker.calls


def test_a_package_without_a_model(broker):
    """Scenario: No main model."""
    with pytest.raises(NoModel, match='no main model'):
        import_model([], broker, log=Log())
    assert broker.calls == []
