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

"""A reference row is recognized the same way in Entities & Test Cases and on
the case page (#1218): by one detector, which reads the forms the removal
(Remove with subtree…) reads. A Relationship instance with one object is a
reference in both views; an object list, several objects or a Property in
neither."""

import pytest

from semforge.cooked.casepage import _attributes
from semforge.cooked.examples import _attribute_node
from semforge.editor.views import _serialise_example

ENTITY = 'urn:plasmacutter:1'
NAME = 'iffBaseEntities:hasFilter'
NGSILD = 'https://uri.etsi.org/ngsi-ld/'

ONE_OBJECT = {
    'plain': {'type': 'Relationship', 'object': 'urn:filter:2'},
    'object as @id': {'type': 'Relationship', 'object': {'@id': 'urn:filter:2'}},
    'prefixed type': {'type': 'ngsi-ld:Relationship', 'object': 'urn:filter:2'},
    'expanded type': {'type': NGSILD + 'Relationship', 'object': 'urn:filter:2'},
    'ngsi-ld:hasObject': {'type': 'Relationship', 'ngsi-ld:hasObject': 'urn:filter:2'},
    'expanded hasObject as @id': {'type': NGSILD + 'Relationship', NGSILD + 'hasObject': [{'@id': 'urn:filter:2'}]},
    'with a datasetId': {'type': 'Relationship', 'object': 'urn:filter:2', 'datasetId': 'urn:ds:a'},
}
NOT_ONE = {
    'object list': {'type': 'ListRelationship', 'objectList': [{'object': 'urn:filter:2'}]},
    'object list, no type': {'objectList': ['urn:filter:2']},
    'two objects': {'type': 'Relationship', 'object': ['urn:filter:2', 'urn:filter:3']},
    'a Property': {'type': 'Property', 'value': 'urn:filter:2'},
    'a Property named object': {'type': 'Property', 'object': 'urn:filter:2'},
}


def case_page_target(instance):
    rows = _attributes({NAME: instance}, [0], {}, {}, ENTITY)
    return rows[0]['target']


def editor_target(instance):
    node = _attribute_node(NAME, instance, ENTITY, [0, NAME], {})
    return _serialise_example(node, 'digest').get('object', '')


@pytest.mark.parametrize('form', sorted(ONE_OBJECT))
def test_a_reference_with_one_object_is_offered_in_both_views(form):
    instance = ONE_OBJECT[form]
    assert case_page_target(instance) == 'urn:filter:2'
    assert editor_target(instance) == 'urn:filter:2'


@pytest.mark.parametrize('form', sorted(NOT_ONE))
def test_anything_else_is_offered_in_neither_view(form):
    instance = NOT_ONE[form]
    assert case_page_target(instance) == ''
    assert editor_target(instance) == ''


@pytest.mark.parametrize('form', sorted(ONE_OBJECT))
def test_the_row_of_one_instance_among_several_is_a_reference(form):
    """The row of one datasetId of a Relationship with several instances."""
    other = {'type': 'Relationship', 'object': 'urn:filter:1', 'datasetId': 'urn:ds:other'}
    instance = dict(ONE_OBJECT[form], datasetId='urn:ds:b')
    node = _attribute_node(NAME, [other, instance], ENTITY, [0, NAME], {})
    rows = {child.dataset_id: _serialise_example(child, 'digest').get('object', '') for child in node.children}
    assert rows == {'urn:ds:other': 'urn:filter:1', 'urn:ds:b': 'urn:filter:2'}
    assert _serialise_example(node, 'digest').get('object', '') == ''      # the attribute row: two instances
    assert [row['target'] for row in _attributes({NAME: [other, instance]}, [0], {}, {}, ENTITY)] == \
        ['urn:filter:1', 'urn:filter:2']
