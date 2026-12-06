#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""A type of the instances without a shape of its own takes its members from the shapes of its supertypes, and it
counts as covered only by a shape that outlasts the finalisation of the type shapes (opcua/instance-coverage)."""
import unittest
from unittest import mock
from rdflib import Graph, Namespace, Literal, BNode
from rdflib.namespace import RDFS, SH
from lib.shacl import Shacl

OPCUA = Namespace("http://opcfoundation.org/UA/")
BASE = Namespace("https://industryfusion.github.io/contexts/ontology/v0/base/")
EX = Namespace("http://example.org/")


class InstanceTypesTestCase(unittest.TestCase):

    def setUp(self):
        import owl2instances
        self.o2i = owl2instances
        self.shacl = Shacl(Graph(), "http://example.org/", BASE, OPCUA)
        self.graph = Graph()
        for sub, sup in ((EX['S2Type'], EX['SType']), (EX['SType'], EX['TopType']),
                         (EX['TopType'], OPCUA['BaseObjectType']), (EX['XType'], EX['PType']),
                         (EX['PType'], EX['RType'])):
            self.graph.add((sub, RDFS.subClassOf, sup))

    def patched(self, **more):
        state = dict(shaclg=self.shacl, g=self.graph, direct_types=set(), scanned_superclasses=set(),
                     rdfutils=mock.Mock(),
                     ignored_hierarchical_references=set(), ignored_references=set(), create=True)
        state.update(more)
        return mock.patch.multiple(self.o2i, **state)

    def rule(self, targetclass):
        shape = self.shacl.get_shape(targetclass) or self.shacl.create_shacl_type(targetclass)
        prop = BNode()
        self.shacl.shaclg.add((shape, SH.property, prop))
        self.shacl.shaclg.add((prop, SH.path, EX['hasNeed']))
        self.shacl.shaclg.add((prop, SH.minCount, Literal(1)))


class TestRegisterSupertypeChain(InstanceTypesTestCase):

    def test_chain_up_to_a_scanned_type(self):
        # SType was scanned: its superclasses are known, and the chain of S2Type stops there
        self.shacl.add_superclass(EX['SType'], EX['TopType'])
        with self.patched():
            self.o2i.register_supertype_chain(EX['S2Type'])
        self.assertEqual(self.shacl.shape_classes(EX['S2Type']), [EX['S2Type'], EX['SType'], EX['TopType']])
        self.assertEqual(self.shacl.superclasses[EX['SType']], [EX['TopType']])

    def test_chain_to_the_top_without_scanned_types(self):
        with self.patched():
            self.o2i.register_supertype_chain(EX['XType'])
        self.assertEqual(self.shacl.shape_classes(EX['XType']), [EX['XType'], EX['PType'], EX['RType']])

    def test_scanned_type_keeps_its_superclasses(self):
        # a scanned type (the root type, or a superclass) has the superclasses its scan recorded, also none
        with self.patched(direct_types={EX['SType']}):
            self.o2i.register_supertype_chain(EX['SType'])
            self.o2i.register_supertype_chain(EX['S2Type'])
        self.assertEqual(self.shacl.shape_classes(EX['SType']), [EX['SType']])
        self.assertEqual(self.shacl.shape_classes(EX['S2Type']), [EX['S2Type'], EX['SType']])
        with self.patched(scanned_superclasses={EX['PType']}):
            self.o2i.register_supertype_chain(EX['XType'])
        self.assertEqual(self.shacl.shape_classes(EX['XType']), [EX['XType'], EX['PType']])

    def test_type_without_supertype(self):
        with self.patched():
            self.o2i.register_supertype_chain(EX['LoneType'])
        self.assertEqual(self.shacl.shape_classes(EX['LoneType']), [EX['LoneType']])


class TestLastingShapedTypes(InstanceTypesTestCase):

    def test_only_direct_types_and_shapes_with_rules(self):
        self.shacl.create_shacl_type(EX['SType'])     # scanned as a type: stays, even without rules
        self.rule(EX['RType'])                         # a superclass with a rule of its own: stays
        self.shacl.create_shacl_type(EX['PType'])     # a superclass without rules: removed by the finalisation
        with self.patched(direct_types={EX['SType']}):
            self.assertEqual(self.o2i.lasting_shaped_types(), {EX['SType'], EX['RType']})


class TestScanUncoveredInstanceTypes(InstanceTypesTestCase):

    def test_scan_or_register(self):
        scanned, seen = [], []

        def needs_own_shape(g, rdfutils, objtype, shaped_types, *ignored):
            seen.append((objtype, set(shaped_types)))
            return objtype == EX['XType']

        def scan_type(node, objtype):
            scanned.append((node, objtype))
            self.o2i.direct_types.add(objtype)
            self.shacl.create_shacl_type(objtype)

        self.graph.add((EX['XTypeNode'], self.o2i.UARDF['definesType'], EX['XType']))
        with self.patched(scan_type=scan_type, direct_types=set()), \
                mock.patch.object(self.o2i.coverage, 'needs_own_shape', needs_own_shape):
            result = self.o2i.scan_uncovered_instance_types([EX['XType'], EX['S2Type']], set())
        self.assertTrue(result)
        self.assertEqual(scanned, [(EX['XTypeNode'], EX['XType'])])
        # the shaped types are asked again after a scan
        self.assertEqual(seen, [(EX['XType'], set()), (EX['S2Type'], {EX['XType']})])
        # the type without its own shape takes its members from its supertypes' shapes
        self.assertEqual(self.shacl.shape_classes(EX['S2Type'])[:2], [EX['S2Type'], EX['SType']])

    def test_nothing_to_scan(self):
        with self.patched(scan_type=mock.Mock()), \
                mock.patch.object(self.o2i.coverage, 'needs_own_shape', mock.Mock(return_value=False)):
            self.assertFalse(self.o2i.scan_uncovered_instance_types([EX['S2Type']], set()))
            self.o2i.scan_type.assert_not_called()


class TestRemovedSuperclassShape(InstanceTypesTestCase):
    """A second finalisation meets superclasses whose shapes the first one removed."""

    def test_no_property_without_a_shape(self):
        self.rule(EX['QType'])
        self.assertIsNone(self.shacl.get_property_from_shape(None, EX['hasNeed']))

    def test_rule_kept_when_the_overridden_shape_is_gone(self):
        from lib.entity import Entity
        self.rule(EX['QType'])
        self.shacl.add_superclass(EX['QType'], EX['PType'])     # PType's shape was removed
        entity = mock.Mock(spec=Entity)
        with self.patched(e=entity, direct_types={EX['QType']}, basens=BASE, opcuans=OPCUA):
            self.o2i.finalize_type_shapes()
        shape = self.shacl.get_shape(EX['QType'])
        self.assertEqual(len(list(self.shacl.shaclg.objects(shape, SH.property))), 1)
        entity.remove_instancetype.assert_not_called()


class TestFinalizeInstanceTypeShapes(InstanceTypesTestCase):

    def run_finalize(self, scans):
        finalize = mock.Mock()
        rescan = mock.Mock(side_effect=scans)
        with self.patched(finalize_type_shapes=finalize, scan_uncovered_instance_types=rescan,
                          lasting_shaped_types=mock.Mock(return_value=set())):
            self.o2i.finalize_instance_type_shapes([EX['XType'], EX['S2Type']])
        return finalize.call_count, rescan.call_count

    def test_finalized_once_when_nothing_was_removed(self):
        self.assertEqual(self.run_finalize([False]), (1, 1))

    def test_finalized_again_after_a_late_scan(self):
        # a type counted on a shape the finalisation removed: it is scanned, and the shapes are finalized again
        self.assertEqual(self.run_finalize([True, False]), (2, 2))

    def test_bounded(self):
        finalize, rescan = self.run_finalize([True] * 10)
        self.assertEqual((finalize, rescan), (4, 3))


if __name__ == '__main__':
    unittest.main()
