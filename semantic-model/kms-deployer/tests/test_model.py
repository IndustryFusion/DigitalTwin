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

"""kms-deployer/model-deployment: what of a package the model target deploys."""

import json
import os

import pytest

from kms_deployer.model import ModelRejected, read_model
from conftest import PUBLISHED, entity, prop, write_component, write_package

ATTR = 'https://example.org/ex/hasStrength'


def by_id(entities):
    return {e['id']: e for e in entities}


def test_only_the_packages_own_model(tmp_path):
    """Scenario: A package with a component."""
    root = str(tmp_path / 'main')
    os.makedirs(root)
    component = write_component(root, 'comp', [entity('urn:comp:1')])
    write_package(root, [entity('urn:main:1')], components=[component])

    entities = read_model(root)

    assert [e['id'] for e in entities] == ['urn:main:1']


def test_an_entity_with_at_id_is_read_with_id(tmp_path):
    """An entity written with "@id" reaches the import as every other: with "id"."""
    plain = entity('urn:main:2')
    plain['@id'] = plain.pop('id')
    root = write_package(str(tmp_path / 'p'), [entity('urn:main:1'), plain])

    entities = read_model(root)

    assert [e['id'] for e in entities] == ['urn:main:1', 'urn:main:2']
    assert all('@id' not in e for e in entities)


def test_three_values_over_time(tmp_path):
    """Scenario: Three values over time."""
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: [
        prop(1, '2026-01-01T10:00:00.000Z'),
        prop(2, '2026-01-01T12:00:00.000Z'),
        prop(3, '2026-01-01T11:00:00.000Z')]})])

    attribute = by_id(read_model(root))['urn:a'][ATTR]

    assert [i['value'] for i in attribute] == [2]


def test_two_datasets(tmp_path):
    """Scenario: Two datasets."""
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: [
        prop(1, '2026-01-01T10:00:00.000Z', 'urn:a'),
        prop(2, '2026-01-01T11:00:00.000Z', 'urn:a'),
        prop(3, '2026-01-01T13:00:00.000Z', 'urn:b'),
        prop(4, '2026-01-01T12:00:00.000Z', 'urn:b')]})])

    attribute = by_id(read_model(root))['urn:a'][ATTR]

    assert sorted((i['datasetId'], i['value']) for i in attribute) == [('urn:a', 2), ('urn:b', 3)]


def test_without_a_timestamp_counts_as_now(tmp_path):
    """Scenario: Without a timestamp."""
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: [
        prop('stamped', '2026-01-01T10:00:00.000Z'), prop('now')]})])

    attribute = by_id(read_model(root))['urn:a'][ATTR]

    assert [i['value'] for i in attribute] == ['now']


def test_a_tie_is_rejected(tmp_path):
    """Scenario: A tie."""
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: [
        prop(1, '2026-01-01T10:00:00.000Z'), prop(2, '2026-01-01T10:00:00.000Z')]})])

    with pytest.raises(ModelRejected) as raised:
        read_model(root)

    assert 'urn:a' in str(raised.value) and 'hasStrength' in str(raised.value)


def test_sub_attributes_collapse_too(tmp_path):
    sub = 'https://example.org/ex/hasTrust'
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: [
        dict(prop(1), **{sub: [prop(1, '2026-01-01T10:00:00.000Z'),
                               prop(9, '2026-01-01T11:00:00.000Z')]})]})])

    attribute = by_id(read_model(root))['urn:a'][ATTR]

    assert [i['value'] for i in attribute[0][sub]] == [9]


def test_documents_with_one_id_are_merged(tmp_path):
    other = 'https://example.org/ex/hasState'
    root = write_package(str(tmp_path / 'p'), [
        entity('urn:a', **{ATTR: [prop(1, '2026-01-01T10:00:00.000Z')]}),
        entity('urn:a', **{ATTR: [prop(2, '2026-01-01T11:00:00.000Z')], other: prop('on')}),
    ])

    entities = read_model(root)

    assert len(entities) == 1
    assert [i['value'] for i in entities[0][ATTR]] == [2]
    assert entities[0][other]['value'] == 'on'


def test_a_single_instance_as_object_is_kept(tmp_path):
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{ATTR: prop(5)})])

    assert by_id(read_model(root))['urn:a'][ATTR]['value'] == 5


def test_entities_name_the_published_context(tmp_path):
    """Scenario: A package context."""
    root = write_package(str(tmp_path / 'p'), [
        dict(entity('urn:a'), **{'@context': 'https://other.example/ctx.jsonld'}),
        entity('urn:b')], published=PUBLISHED)

    assert {e['@context'] for e in read_model(root)} == {PUBLISHED}


def test_without_a_published_context_the_entities_keep_theirs(tmp_path):
    own = 'https://other.example/ctx.jsonld'
    root = write_package(str(tmp_path / 'p'), [dict(entity('urn:a'), **{'@context': own})])

    assert read_model(root)[0]['@context'] == own


def test_a_model_instance_directory(tmp_path):
    root = write_package(str(tmp_path / 'p'), [])
    os.unlink(os.path.join(root, 'model-instance.jsonld'))
    os.makedirs(os.path.join(root, 'model-instance'))
    for name, eid in (('b.jsonld', 'urn:b'), ('a.jsonld', 'urn:a')):
        with open(os.path.join(root, 'model-instance', name), 'w') as handle:
            json.dump(entity(eid), handle)

    assert sorted(e['id'] for e in read_model(root)) == ['urn:a', 'urn:b']


def test_an_entity_without_id_is_rejected(tmp_path):
    root = write_package(str(tmp_path / 'p'), [{'type': 'X'}])

    with pytest.raises(ModelRejected):
        read_model(root)
