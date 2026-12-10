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
"""Which children of an instance owl2instances.py takes for a member with a fixed name that its declarations
declare (#1348): such a child is never an instance of a placeholder, whether or not the member has rules."""
import unittest
from types import SimpleNamespace

from rdflib import Graph, Namespace, URIRef

import owl2instances

TEST = Namespace('http://my.test/')
OTHER = Namespace('http://other.test/')
GLOBALS = ('g', 'rdfutils')


class TestDeclaredFixedMember(unittest.TestCase):
    def setUp(self):
        # AlphaType's type node declares the object Inner and the placeholder <Part>; its supertype's node
        # declares Status
        self.g = Graph()
        self.alpha, self.base = URIRef('urn:node:alpha'), URIRef('urn:node:base')
        self.inner, self.part, self.status = URIRef('urn:node:inner'), URIRef('urn:node:part'), \
            URIRef('urn:node:status')
        self.g.add((self.alpha, TEST.hasInner, self.inner))
        self.g.add((self.alpha, TEST['has%3CPart%3E'], self.part))
        self.g.add((self.base, TEST.hasStatus, self.status))
        # a declaration that names its child <Drive> with the modelling rule Optional, as companion
        # specifications do in nested declarations: the name, not the rule, makes it a placeholder
        self.drive = URIRef('urn:node:drive')
        self.g.add((self.base, TEST['has%3CDrive%3E'], self.drive))
        placeholders = {self.part}
        rdfutils = SimpleNamespace(
            get_modelling_rule=lambda graph, node, rule, instancetype: (True, node in placeholders))
        self.saved = tuple(getattr(owl2instances, name, None) for name in GLOBALS)
        for name, value in zip(GLOBALS, (self.g, rdfutils)):
            setattr(owl2instances, name, value)

    def tearDown(self):
        for name, value in zip(GLOBALS, self.saved):
            setattr(owl2instances, name, value)

    def test_a_member_the_type_declares(self):
        self.assertTrue(owl2instances.declares_fixed_member([self.alpha, self.base], TEST.hasInner))

    def test_a_member_a_supertype_declares(self):
        self.assertTrue(owl2instances.declares_fixed_member([self.alpha, self.base], str(TEST.hasStatus)))

    def test_a_placeholder_is_no_fixed_member(self):
        # a child that keeps the placeholder's own browse name <Part> stays an instance of <Part>
        self.assertFalse(owl2instances.declares_fixed_member([self.alpha, self.base], TEST['has%3CPart%3E']))

    def test_a_placeholder_name_with_another_modelling_rule_is_no_fixed_member(self):
        self.assertFalse(owl2instances.declares_fixed_member([self.alpha, self.base], TEST['has%3CDrive%3E']))

    def test_a_name_no_declaration_declares(self):
        self.assertFalse(owl2instances.declares_fixed_member([self.alpha, self.base], TEST.hasSensor1))

    def test_the_same_name_in_another_namespace(self):
        # a QualifiedName of another namespace is no member with that fixed name (opcua/member-identity)
        self.assertFalse(owl2instances.declares_fixed_member([self.alpha, self.base], OTHER.hasInner))

    def test_without_declarations_or_bridge(self):
        self.assertFalse(owl2instances.declares_fixed_member([], TEST.hasInner))
        self.assertFalse(owl2instances.declares_fixed_member(None, TEST.hasInner))
        self.assertFalse(owl2instances.declares_fixed_member([self.alpha], None))


if __name__ == '__main__':
    unittest.main()
