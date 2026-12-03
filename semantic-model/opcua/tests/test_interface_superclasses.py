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
"""A type is a subclass of the interfaces it implements: the members of an interface are in the
interface's own shape, not copied into the shape of every type that implements it."""
import unittest
from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, OWL, SH
from lib.utils import RdfUtils, UARDF
from lib.shacl import Shacl
from lib.entity import Entity

OPCUA = Namespace("http://opcfoundation.org/UA/")
BASE = Namespace("https://industryfusion.github.io/contexts/ontology/v0/base/")
EX = Namespace("http://example.org/")


def type_node(g, cls, supercls=None):
    """A type node defining `cls` (subclass of `supercls`)."""
    node = URIRef(f"{cls}Node")
    g.add((node, UARDF['definesType'], cls))
    if supercls is not None:
        g.add((cls, RDFS.subClassOf, supercls))
    return node


class TestTypeInterfaces(unittest.TestCase):
    """The hierarchy walk of lib/utils.py."""

    def setUp(self):
        self.utils = RdfUtils(BASE, OPCUA)
        self.g = Graph()
        type_node(self.g, OPCUA['BaseObjectType'])
        type_node(self.g, OPCUA['BaseInterfaceType'], OPCUA['BaseObjectType'])
        self.iface1_node = type_node(self.g, EX['IOneType'], OPCUA['BaseInterfaceType'])
        self.iface2_node = type_node(self.g, EX['ITwoType'], OPCUA['BaseInterfaceType'])
        self.sub_iface_node = type_node(self.g, EX['ISubOneType'], EX['IOneType'])
        self.wrong_node = type_node(self.g, EX['WrongInterface'], OPCUA['BaseObjectType'])
        self.super_node = type_node(self.g, EX['SuperType'], OPCUA['BaseObjectType'])
        self.type_node = type_node(self.g, EX['MyType'], EX['SuperType'])
        self.g.add((self.type_node, OPCUA['HasInterface'], self.sub_iface_node))
        self.g.add((self.type_node, OPCUA['HasInterface'], self.iface2_node))
        self.g.add((self.type_node, OPCUA['HasInterface'], self.wrong_node))
        self.g.add((self.super_node, OPCUA['HasInterface'], self.iface2_node))

    def test_get_interfaces_follows_every_interface(self):
        # every HasInterface counts (not only the first), each with its supertypes below BaseInterfaceType
        with self.assertWarns(UserWarning):
            result = self.utils.get_interfaces(self.g, self.type_node)
        self.assertEqual(result, [(EX['ISubOneType'], self.sub_iface_node), (EX['IOneType'], self.iface1_node),
                                  (EX['ITwoType'], self.iface2_node)])

    def test_get_type_interfaces(self):
        # only the interfaces themselves, without their supertypes, and only real interfaces
        with self.assertWarns(UserWarning):
            result = self.utils.get_type_interfaces(self.g, self.type_node)
        self.assertEqual(result, [(EX['ISubOneType'], self.sub_iface_node), (EX['ITwoType'], self.iface2_node)])
        self.assertEqual(self.utils.get_type_interfaces(self.g, self.iface1_node), [])

    def test_hierarchy_without_type_interfaces(self):
        with self.assertWarns(UserWarning):
            full = self.utils.get_all_supertypes_and_interfaces(self.g, EX['MyType'], self.type_node)
        self.assertIn((EX['ITwoType'], self.iface2_node), full)
        without = self.utils.get_all_supertypes_and_interfaces(self.g, EX['MyType'], self.type_node,
                                                               type_interfaces=False)
        self.assertEqual(without, [(EX['MyType'], self.type_node), (EX['SuperType'], self.super_node)])

    def test_declaration_interfaces_stay_in_the_hierarchy(self):
        # the interfaces an instance declaration adds are additions of the declaration
        declaration = EX['declaration']
        self.g.add((declaration, OPCUA['HasInterface'], self.iface1_node))
        without = self.utils.get_all_supertypes_and_interfaces(self.g, EX['SuperType'], declaration,
                                                               type_interfaces=False)
        self.assertEqual(without, [(None, declaration), (EX['IOneType'], self.iface1_node),
                                   (EX['SuperType'], self.super_node)])

    def test_get_interface_subclasses(self):
        declaration = EX['declaration']
        self.g.add((declaration, OPCUA['HasInterface'], self.iface1_node))  # no type: no subclass
        with self.assertWarns(UserWarning):
            result = self.utils.get_interface_subclasses(self.g)
        self.assertEqual(result, [(EX['MyType'], EX['ISubOneType']), (EX['MyType'], EX['ITwoType']),
                                  (EX['SuperType'], EX['ITwoType'])])


class TestInterfaceShapes(unittest.TestCase):
    """The member lookups of lib/shacl.py search the shapes of the interfaces a class implements."""

    def setUp(self):
        self.shacl = Shacl(Graph(), "http://example.org/", BASE, OPCUA)
        self.type_shape = self.shacl.create_shacl_type(EX['MyType'])
        self.iface_shape = self.shacl.create_shacl_type(EX['IOneType'])
        self.own = self.add_relationship(self.type_shape, EX['hasOwn'], EX['OwnType'], mincount=1)
        self.member = self.add_relationship(self.iface_shape, EX['hasMember'], EX['MemberType'])
        self.placeholder = self.add_relationship(self.iface_shape, EX['hasItem'], EX['ItemType'])
        self.shacl.shaclg.add((self.placeholder, BASE['isPlaceHolder'], Literal(True)))

    def add_relationship(self, shape, path, cls, mincount=0):
        g = self.shacl.shaclg
        prop, obj = URIRef(f"{path}Property"), URIRef(f"{path}Object")
        g.add((shape, SH.property, prop))
        g.add((prop, SH.path, path))
        g.add((prop, SH.minCount, Literal(mincount)))
        g.add((prop, SH.maxCount, Literal(1)))
        g.add((prop, SH.property, obj))
        g.add((obj, SH.path, URIRef("https://uri.etsi.org/ngsi-ld/hasObject")))
        g.add((obj, SH['class'], cls))
        return prop

    def test_shape_classes(self):
        self.assertEqual(self.shacl.shape_classes(EX['MyType']), [EX['MyType']])
        self.shacl.add_interface(EX['MyType'], EX['IOneType'])
        self.shacl.add_interface(EX['MyType'], EX['IOneType'])
        self.assertEqual(self.shacl.shape_classes(EX['MyType']), [EX['MyType'], EX['IOneType']])
        self.assertEqual(self.shacl.shape_classes(None), [None])

    def test_members_of_interfaces(self):
        self.assertIsNone(self.shacl._get_property(EX['MyType'], EX['hasMember']))
        self.assertFalse(self.shacl.is_placeholder(EX['MyType'], EX['hasItem']))
        self.shacl.add_interface(EX['MyType'], EX['IOneType'])
        self.assertEqual(self.shacl._get_property(EX['MyType'], EX['hasMember']), self.member)
        self.assertEqual(self.shacl._get_property(EX['MyType'], EX['hasOwn']), self.own)
        self.assertTrue(self.shacl.is_placeholder(EX['MyType'], EX['hasItem']))
        self.assertIsNone(self.shacl._get_property(EX['MyType'], EX['hasNothing']))

    def test_type_has_rules_through_interfaces(self):
        empty = EX['EmptyType']
        self.shacl.create_shacl_type(empty)
        self.assertFalse(self.shacl.type_has_rules(empty))
        self.shacl.add_interface(empty, EX['IOneType'])
        self.assertTrue(self.shacl.type_has_rules(empty))
        self.assertFalse(self.shacl.type_has_rules(None))

    def test_modelling_rule_and_path_of_interface_members(self):
        args = ('Member', EX['MyType'], EX['MemberType'], 'has')
        self.assertEqual(self.shacl.get_modelling_rule_and_path(*args), (True, True, None))
        self.shacl.add_interface(EX['MyType'], EX['IOneType'])
        self.assertEqual(self.shacl.get_modelling_rule_and_path(*args), (True, False, EX['hasMember']))
        # the own shape is asked first
        self.assertEqual(self.shacl.get_modelling_rule_and_path('Own', EX['MyType'], EX['OwnType'], 'has'),
                         (False, False, EX['hasOwn']))


class TestInterfaceKnowledge(unittest.TestCase):

    def test_add_subclass_of(self):
        entity = Entity(Namespace("http://example.org/entity/"), BASE, OPCUA)
        entity.add_subclass_of(EX['MyType'], EX['IOneType'])
        g = entity.get_graph()
        self.assertIn((EX['MyType'], RDFS.subClassOf, EX['IOneType']), g)
        self.assertIn((EX['MyType'], RDF.type, OWL.Class), g)
        self.assertIn((EX['IOneType'], RDF.type, OWL.Class), g)


if __name__ == '__main__':
    unittest.main()
