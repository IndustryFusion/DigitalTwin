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
"""A SPARQL rule switched off by an override stays silent in SemForge's tests
(openspec change gh-1300-opcua-rulesets, task 4.5): the rule EURange of the
OPC UA core rule set, held as a component."""
import os
import shutil

import pytest

from semforge.package import component_ops as ops
from semforge.package.releases import run_tests

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'opcua', 'rulesets', 'core'))
VIOLATING = os.path.join(CORE, 'examples', 'test_EURange', 'bad', 'above.jsonld')

EXPECTATIONS = """examples:
  - path: above.jsonld
    description: A value above its EURange, with the rule EURange switched off.
    expect: valid
"""

pytestmark = pytest.mark.skipif(not os.path.isdir(CORE), reason='no OPC UA rule sets here')


@pytest.fixture
def consumer(tmp_path):
    """A package with uarules-core as its component, and an example whose
    value lies above its EURange that says it is valid."""
    root = str(tmp_path / 'consumer')
    ops.add(root, CORE)
    cases = os.path.join(root, 'examples', 'test_switched_off', 'good')
    os.makedirs(cases)
    shutil.copy(VIOLATING, os.path.join(cases, 'above.jsonld'))
    with open(os.path.join(cases, 'expectations.yaml'), 'w', encoding='utf-8') as handle:
        handle.write(EXPECTATIONS)
    return root


def test_the_rule_fires_while_it_is_on(consumer):
    assert any('above.jsonld' in failure for failure in run_tests(consumer).failing)


def test_a_switched_off_rule_stays_silent(consumer):
    applied = ops.add_override(consumer, 'uarules:EURange', deactivate=True)
    assert applied.matched
    assert run_tests(consumer).failing == []
