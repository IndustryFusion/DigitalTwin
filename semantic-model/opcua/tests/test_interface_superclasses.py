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
from rdflib import Graph, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDF, RDFS, OWL, SH
from lib.utils import RdfUtils, UARDF
from lib.shacl import Shacl
from lib.entity import Entity

OPCUA = Namespace("http://opcfoundation.org/UA/")
BASE = Namespace("https://industryfusion.github.io/contexts/ontology/v0/base/")
EX = Namespace("http://example.org/")


def relationship(g, shape, path, cls, mincount=0):
    """A relationship property shape of `shape`, with blank nodes as the generator writes it."""
    prop, obj = BNode(), BNode()
    g.add((shape, SH.property, prop))
    g.add((prop, SH.path, path))
    g.add((prop, SH.minCount, Literal(mincount)))
    g.add((prop, SH.maxCount, Literal(1)))
    g.add((prop, SH.property, obj))
    g.add((obj, SH.path, URIRef("https://uri.etsi.org/ngsi-ld/hasObject")))
    g.add((obj, SH['class'], cls))
    return prop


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
        # an interface below BaseObjectType instead of BaseInterfaceType: a warning, and it still counts
        self.assertEqual(result, [(EX['ISubOneType'], self.sub_iface_node), (EX['IOneType'], self.iface1_node),
                                  (EX['ITwoType'], self.iface2_node), (EX['WrongInterface'], self.wrong_node)])

    def test_get_type_interfaces(self):
        # only the interfaces themselves, without their supertypes; one below BaseObjectType is kept (warning),
        # so that its members are still validated
        with self.assertWarns(UserWarning):
            result = self.utils.get_type_interfaces(self.g, self.type_node)
        self.assertEqual(result, [(EX['ISubOneType'], self.sub_iface_node), (EX['ITwoType'], self.iface2_node),
                                  (EX['WrongInterface'], self.wrong_node)])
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
                                  (EX['MyType'], EX['WrongInterface']), (EX['SuperType'], EX['ITwoType'])])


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
        return relationship(self.shacl.shaclg, shape, path, cls, mincount)

    def test_shape_classes(self):
        self.assertEqual(self.shacl.shape_classes(EX['MyType']), [EX['MyType']])
        self.shacl.add_superclass(EX['MyType'], EX['IOneType'])
        self.shacl.add_superclass(EX['MyType'], EX['IOneType'])
        self.assertEqual(self.shacl.shape_classes(EX['MyType']), [EX['MyType'], EX['IOneType']])
        self.assertEqual(self.shacl.shape_classes(None), [None])

    def test_shape_classes_are_resolved_when_asked(self):
        # MyType is recorded before its superclass knows its own superclasses (a scan in progress): the
        # hierarchy is complete anyway, depth first, nearest first, each class once
        self.shacl.add_superclass(EX['MyType'], EX['SuperType'])
        self.shacl.add_superclass(EX['SuperType'], EX['IOneType'])
        self.shacl.add_superclass(EX['SuperType'], EX['TopType'])
        self.shacl.add_superclass(EX['IOneType'], EX['TopType'])
        self.assertEqual(self.shacl.shape_classes(EX['MyType']),
                         [EX['MyType'], EX['SuperType'], EX['IOneType'], EX['TopType']])

    def test_fixed_member_of_a_superclass_wins_over_an_own_placeholder(self):
        # SuperType declares the fixed member ItemA; MyType declares the placeholder Item<no>
        super_shape = self.shacl.create_shacl_type(EX['SuperType'])
        self.add_relationship(super_shape, EX['hasItemA'], EX['XType'])
        placeholder = self.add_relationship(self.type_shape, EX['hasItem'], EX['YType'])
        self.shacl.shaclg.add((placeholder, BASE['isPlaceHolder'], Literal(True)))
        self.shacl.shaclg.add((placeholder, BASE['hasPlaceHolderPattern'], Literal('Item[0-9A-Za-z]*')))
        self.shacl.add_superclass(EX['MyType'], EX['SuperType'])
        self.assertEqual(self.shacl.get_modelling_rule_and_path('ItemA', EX['MyType'], EX['XType'], 'has')[2],
                         EX['hasItemA'])
        # another child is still an instance of the placeholder
        self.assertEqual(self.shacl.get_modelling_rule_and_path('Item7', EX['MyType'], EX['YType'], 'has')[2],
                         EX['hasItem'])

    def test_invalid_placeholder_pattern_loses_only_its_own_matches(self):
        broken = self.add_relationship(self.type_shape, EX['hasBroken'], EX['YType'])
        self.shacl.shaclg.add((broken, BASE['hasPlaceHolderPattern'], Literal('Item[')))
        with self.assertWarns(UserWarning):
            self.assertEqual(self.shacl.get_modelling_rule_and_path('Own', EX['MyType'], EX['OwnType'], 'has'),
                             (False, False, EX['hasOwn']))

    def test_members_of_interfaces(self):
        self.assertIsNone(self.shacl._get_property(EX['MyType'], EX['hasMember']))
        self.assertFalse(self.shacl.is_placeholder(EX['MyType'], EX['hasItem']))
        self.shacl.add_superclass(EX['MyType'], EX['IOneType'])
        self.assertEqual(self.shacl._get_property(EX['MyType'], EX['hasMember']), self.member)
        self.assertEqual(self.shacl._get_property(EX['MyType'], EX['hasOwn']), self.own)
        self.assertTrue(self.shacl.is_placeholder(EX['MyType'], EX['hasItem']))
        self.assertIsNone(self.shacl._get_property(EX['MyType'], EX['hasNothing']))

    def test_type_has_rules_through_interfaces(self):
        empty = EX['EmptyType']
        self.shacl.create_shacl_type(empty)
        self.assertFalse(self.shacl.type_has_rules(empty))
        self.shacl.add_superclass(empty, EX['IOneType'])
        self.assertTrue(self.shacl.type_has_rules(empty))
        self.assertFalse(self.shacl.type_has_rules(None))

    def test_modelling_rule_and_path_of_interface_members(self):
        args = ('Member', EX['MyType'], EX['MemberType'], 'has')
        self.assertEqual(self.shacl.get_modelling_rule_and_path(*args), (True, True, None))
        self.shacl.add_superclass(EX['MyType'], EX['IOneType'])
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

    def test_remove_instancetype(self):
        entity = Entity(Namespace("http://example.org/entity/"), BASE, OPCUA)
        entity.add_instancetype(EX['MyType'], EX['hasPart'])
        entity.remove_instancetype(EX['MyType'], EX['hasPart'])
        self.assertEqual(list(entity.get_graph().objects(EX['hasPart'], RDFS.domain)), [])


class TestDefaultEnumerationValue(unittest.TestCase):
    """Entity.get_default_contentclasses: the default of an enumeration variable without a value follows its value
    rank, as JsonLd.get_default_value does for other data types."""

    def setUp(self):
        self.entity = Entity(Namespace("http://example.org/entity/"), BASE, OPCUA)
        self.entity.get_default_contentclass = lambda contentclass: EX['Default']
        self.g = Graph()

    def dimensions(self, *lengths):
        from rdflib.collection import Collection
        head = BNode()
        Collection(self.g, head, [Literal(n) for n in lengths])
        return head

    def default(self, rank, dimensions=None):
        return self.entity.get_default_contentclasses(self.g, EX['Enumeration'], rank, dimensions)

    def test_scalar(self):
        for rank in (None, Literal(-1), Literal(-2), Literal(-3)):
            self.assertEqual(self.default(rank), EX['Default'])

    def test_array_without_dimensions_is_empty(self):
        # an array whose instance gives no ArrayDimensions: the empty list, not the scalar default
        self.assertEqual(self.default(Literal(1)), [])
        self.assertEqual(self.default(Literal(0)), [])
        self.assertEqual(self.default(Literal(1), self.dimensions(0)), [])

    def test_array_with_fixed_length(self):
        self.assertEqual(self.default(Literal(1), self.dimensions(2)), [EX['Default'], EX['Default']])
        self.assertEqual(self.default(Literal(2), self.dimensions(2, 3)), [EX['Default']] * 6)

    def test_array_without_default_instance(self):
        self.entity.get_default_contentclass = lambda contentclass: None
        self.assertEqual(self.default(Literal(1), self.dimensions(2)), [])
        self.assertIsNone(self.default(Literal(-1)))


class TestSharedEnumerationMembers(unittest.TestCase):
    """A member may belong to several enumerations, with a value node for each: values and defaults are those of
    the enumeration asked for (Entity.get_contentclass, Entity.get_default_contentclass)."""

    def setUp(self):
        self.entity = Entity(Namespace("http://example.org/entity/"), BASE, OPCUA)
        g = self.entity.get_graph()
        # ModeA: OTHER = 0, OFF = 1; ModeB: OFF = -1, OTHER = 1
        for member, enumeration, value in ((EX['OTHER'], EX['ModeA'], 0), (EX['OFF'], EX['ModeA'], 1),
                                           (EX['OFF'], EX['ModeB'], -1), (EX['OTHER'], EX['ModeB'], 1)):
            node = URIRef(f"{member}{enumeration.split('/')[-1]}Value")
            g.add((member, RDF.type, enumeration))
            g.add((member, BASE['hasValueNode'], node))
            g.add((node, RDF.type, BASE['ValueNode']))
            g.add((node, BASE['hasValueClass'], enumeration))
            g.add((node, BASE['hasEnumValue'], Literal(value)))

    def test_value_of_the_enumeration_asked_for(self):
        self.assertEqual(self.entity.get_contentclass(EX['ModeA'], Literal(0)), EX['OTHER'])
        self.assertEqual(self.entity.get_contentclass(EX['ModeA'], Literal(1)), EX['OFF'])
        self.assertEqual(self.entity.get_contentclass(EX['ModeB'], Literal(1)), EX['OTHER'])
        self.assertEqual(self.entity.get_contentclass(EX['ModeB'], Literal(-1)), EX['OFF'])
        self.assertIsNone(self.entity.get_contentclass(EX['ModeB'], Literal(0)))

    def test_default_is_the_lowest_value_of_the_enumeration(self):
        self.assertEqual(self.entity.get_default_contentclass(EX['ModeA']), EX['OTHER'])
        self.assertEqual(self.entity.get_default_contentclass(EX['ModeB']), EX['OFF'])

    def test_default_tie_is_broken_by_name(self):
        g = self.entity.get_graph()
        node = URIRef(f"{EX['ALSO']}ModeAValue")
        g.add((EX['ALSO'], RDF.type, EX['ModeA']))
        g.add((EX['ALSO'], BASE['hasValueNode'], node))
        g.add((node, BASE['hasValueClass'], EX['ModeA']))
        g.add((node, BASE['hasEnumValue'], Literal(0)))
        self.assertEqual(self.entity.get_default_contentclass(EX['ModeA']), EX['ALSO'])


class TestDeclaringTypeShapes(unittest.TestCase):
    """Every declaration is in the shape of the type which declares it: owl2instances.finalize_type_shapes
    and the helpers of lib/shacl.py it uses."""

    def setUp(self):
        self.shacl = Shacl(Graph(), "http://example.org/", BASE, OPCUA)
        self.entity = Entity(Namespace("http://example.org/entity/"), BASE, OPCUA)
        self.super_shape = self.shacl.create_shacl_type(EX['SuperType'])
        self.type_shape = self.shacl.create_shacl_type(EX['MyType'])
        self.shacl.add_superclass(EX['MyType'], EX['SuperType'])
        self.graph = Graph()           # the ontologies: the class hierarchy
        for sub, sup in ((EX['MyType'], EX['SuperType']), (EX['SubPart'], EX['Part'])):
            self.graph.add((sub, RDFS.subClassOf, sup))

    def relationship(self, shape, path, cls, mincount=0):
        return relationship(self.shacl.shaclg, shape, path, cls, mincount)

    def finalize(self, direct=(EX['MyType'],)):
        import owl2instances
        state = {'shaclg': self.shacl, 'e': self.entity, 'g': self.graph, 'direct_types': set(direct),
                 'basens': BASE, 'opcuans': OPCUA}
        saved = {name: getattr(owl2instances, name, None) for name in state}
        try:
            for name, value in state.items():
                setattr(owl2instances, name, value)
            owl2instances.finalize_type_shapes()
        finally:
            for name, value in saved.items():
                setattr(owl2instances, name, value)

    def paths(self, shape):
        return sorted(str(self.shacl.shaclg.value(p, SH.path)).split('/')[-1]
                      for p in self.shacl.shaclg.objects(shape, SH.property))

    def domains(self, attribute):
        return set(self.entity.get_graph().objects(attribute, RDFS.domain))

    def test_split_own_declarations(self):
        import owl2instances
        hierarchy = [(None, EX['decl']), (EX['IOneType'], EX['ifacenode']), (EX['MyType'], EX['typenode']),
                     (EX['SuperType'], EX['supernode']), (EX['TopType'], EX['topnode'])]
        own, supertype = owl2instances.split_own_declarations(hierarchy, EX['MyType'])
        self.assertEqual(own, hierarchy[:3])
        self.assertEqual(supertype, (EX['SuperType'], EX['supernode']))
        self.assertEqual(owl2instances.split_own_declarations(hierarchy[:3], EX['MyType']), (hierarchy[:3], None))

    def test_same_and_remove_property(self):
        first = self.relationship(self.super_shape, EX['hasPart'], EX['Part'])
        second = self.relationship(self.type_shape, EX['hasPart'], EX['Part'])
        narrowed = self.relationship(self.type_shape, EX['hasOther'], EX['SubPart'])
        self.assertTrue(self.shacl.same_property(first, second))
        self.assertFalse(self.shacl.same_property(first, narrowed))
        self.shacl.remove_property(self.type_shape, second)
        self.assertEqual(self.paths(self.type_shape), ['hasOther'])
        self.assertEqual(list(self.shacl.shaclg.triples((second, None, None))), [])

    def test_get_shape_and_own_rules(self):
        self.assertEqual(self.shacl.get_shape(EX['MyType']), self.type_shape)
        self.assertIsNone(self.shacl.get_shape(EX['Unknown']))
        self.assertFalse(self.shacl.type_has_own_rules(EX['SuperType']))
        self.relationship(self.super_shape, EX['hasPart'], EX['Part'])
        self.assertTrue(self.shacl.type_has_own_rules(EX['SuperType']))
        self.assertFalse(self.shacl.type_has_own_rules(EX['MyType']))   # inherited only
        self.assertTrue(self.shacl.type_has_rules(EX['MyType']))
        self.shacl.add_superclass(EX['MyType'], EX['MyType'])           # a class is no superclass of itself
        self.assertEqual(self.shacl.shape_classes(EX['MyType']), [EX['MyType'], EX['SuperType']])

    def test_identical_redeclaration_is_dropped(self):
        self.relationship(self.super_shape, EX['hasPart'], EX['Part'])
        self.relationship(self.type_shape, EX['hasPart'], EX['Part'])
        self.entity.add_instancetype(EX['SuperType'], EX['hasPart'])
        self.entity.add_instancetype(EX['MyType'], EX['hasPart'])
        self.finalize()
        self.assertEqual(self.paths(self.type_shape), [])
        self.assertEqual(self.paths(self.super_shape), ['hasPart'])
        self.assertEqual(self.domains(EX['hasPart']), {EX['SuperType']})

    def test_narrowed_redeclaration_stays(self):
        self.relationship(self.super_shape, EX['hasPart'], EX['Part'])
        self.relationship(self.type_shape, EX['hasPart'], EX['SubPart'], mincount=1)
        self.entity.add_instancetype(EX['SuperType'], EX['hasPart'])
        self.entity.add_instancetype(EX['MyType'], EX['hasPart'])
        self.finalize()
        self.assertEqual(self.paths(self.type_shape), ['hasPart'])
        # the attribute is declared by the supertype; the override narrows it
        self.assertEqual(self.domains(EX['hasPart']), {EX['SuperType']})

    def test_inconsistent_class_is_reported(self):
        self.relationship(self.super_shape, EX['hasPart'], EX['Part'])
        self.relationship(self.type_shape, EX['hasPart'], EX['Other'])
        with self.assertWarns(UserWarning) as caught:
            self.finalize()
        self.assertTrue(any('SUBCLASS_INCONSISTENCY' in str(w.message) for w in caught.warnings))
        self.assertEqual(self.paths(self.type_shape), ['hasPart'])

    def test_empty_superclass_shapes_are_removed(self):
        # SuperType holds nothing and is only a superclass: no shape; MyType is a type of its own: kept
        self.finalize()
        self.assertIsNone(self.shacl.get_shape(EX['SuperType']))
        self.assertEqual(self.shacl.get_shape(EX['MyType']), self.type_shape)
        self.assertFalse(self.shacl.type_has_rules(EX['MyType']))

    def test_unrelated_superclasses_are_both_domains(self):
        # MyType implements IFace and is a SuperType; both declare hasManufacturer, MyType does not
        iface_shape = self.shacl.create_shacl_type(EX['IFace'])
        self.shacl.superclasses[EX['MyType']] = [EX['IFace'], EX['SuperType']]   # interfaces first, as scanned
        self.relationship(iface_shape, EX['hasManufacturer'], EX['Part'], mincount=1)
        self.relationship(self.super_shape, EX['hasManufacturer'], EX['Part'])
        self.entity.add_instancetype(EX['IFace'], EX['hasManufacturer'])
        self.entity.add_instancetype(EX['SuperType'], EX['hasManufacturer'])
        self.finalize()
        self.assertEqual(self.domains(EX['hasManufacturer']), {EX['IFace'], EX['SuperType']})
        self.assertEqual(self.paths(iface_shape), ['hasManufacturer'])
        self.assertEqual(self.paths(self.super_shape), ['hasManufacturer'])

    def test_redeclaration_is_compared_with_the_interface_first(self):
        # identical to IFace's (mandatory) declaration, narrower than SuperType's: dropped, as IFace is nearest
        iface_shape = self.shacl.create_shacl_type(EX['IFace'])
        self.shacl.superclasses[EX['MyType']] = [EX['IFace'], EX['SuperType']]
        self.relationship(iface_shape, EX['hasManufacturer'], EX['Part'], mincount=1)
        self.relationship(self.super_shape, EX['hasManufacturer'], EX['Part'])
        self.relationship(self.type_shape, EX['hasManufacturer'], EX['Part'], mincount=1)
        for cls in ('IFace', 'SuperType', 'MyType'):
            self.entity.add_instancetype(EX[cls], EX['hasManufacturer'])
        self.finalize()
        self.assertEqual(self.paths(self.type_shape), [])
        self.assertEqual(self.domains(EX['hasManufacturer']), {EX['IFace'], EX['SuperType']})

    def common_classes(self):
        for cls in ('AType', 'BType'):
            self.graph.add((EX[cls], RDFS.subClassOf, EX['CommonType']))
        self.graph.add((EX['CommonType'], RDFS.subClassOf, OPCUA['BaseObjectType']))

    def classes(self, prop):
        obj = self.shacl.shaclg.value(prop, SH.property)
        return set(self.shacl.shaclg.objects(obj, SH['class']))

    def test_folder_redeclaration_takes_the_common_supertype(self):
        # a folder type organizes objects of either class, as one shape did when it held both
        self.graph.add((EX['SuperType'], RDFS.subClassOf, OPCUA['FolderType']))
        self.common_classes()
        inherited = self.relationship(self.super_shape, EX['hasItem'], EX['BType'])
        self.relationship(self.type_shape, EX['hasItem'], EX['AType'])
        with self.assertWarns(UserWarning) as caught:
            self.finalize()
        self.assertTrue(any('FOLDER_INCONSISTENCY' in str(w.message) for w in caught.warnings))
        self.assertEqual(self.classes(inherited), {EX['CommonType']})
        self.assertEqual(self.paths(self.type_shape), [])     # identical after widening: dropped

    def test_narrowed_non_hierarchical_reference_of_a_non_folder_stays(self):
        # outside folders a non-hierarchical reference is a member like any other: a subclass narrows it
        self.graph.add((EX['BSubType'], RDFS.subClassOf, EX['BType']))
        inherited = self.relationship(self.super_shape, EX['ConnectsTo'], EX['BType'], mincount=1)
        own = self.relationship(self.type_shape, EX['ConnectsTo'], EX['BSubType'], mincount=1)
        for prop in (inherited, own):
            self.shacl.shaclg.add((prop, RDF.type, BASE['PeerRelationship']))
        self.finalize()
        self.assertEqual(self.classes(inherited), {EX['BType']})
        self.assertEqual(self.classes(own), {EX['BSubType']})

    def test_scan_superclasses_scans_each_once_and_records_nearest_first(self):
        import owl2instances
        from unittest import mock
        scanned = []

        def fake_scan_type(node, instancetype, shape_node=None, inherited=False):
            scanned.append((instancetype, node, inherited))
            if instancetype == EX['SuperType']:      # the supertype inherits TopType
                self.shacl.add_superclass(EX['SuperType'], EX['TopType'])
            return True

        own = [(None, EX['decl']), (EX['NewType'], EX['typenode'])]
        rdfutils = mock.Mock()
        rdfutils.get_type_interfaces.return_value = [(EX['IOne'], EX['ionenode']), (EX['ITwo'], EX['itwonode'])]
        with mock.patch.multiple(owl2instances, rdfutils=rdfutils, scan_type=fake_scan_type, shaclg=self.shacl,
                                 g=self.graph, scanned_superclasses=set(), create=True):
            owl2instances.scan_superclasses(EX['NewType'], own, (EX['SuperType'], EX['supernode']))
            owl2instances.scan_superclasses(EX['OtherType'], [(EX['OtherType'], EX['othernode'])],
                                            (EX['SuperType'], EX['supernode']))
        # the declaration entry (None) is skipped; each superclass is scanned once, as an inherited type
        rdfutils.get_type_interfaces.assert_any_call(self.graph, EX['typenode'])
        self.assertEqual(scanned, [(EX['IOne'], EX['ionenode'], True), (EX['ITwo'], EX['itwonode'], True),
                                   (EX['SuperType'], EX['supernode'], True)])
        # interfaces before the supertype, then what the supertype inherits
        self.assertEqual(self.shacl.shape_classes(EX['NewType']),
                         [EX['NewType'], EX['IOne'], EX['ITwo'], EX['SuperType'], EX['TopType']])
        self.assertEqual(self.shacl.shape_classes(EX['OtherType'])[-2:], [EX['SuperType'], EX['TopType']])

    def test_binding_of_value_rank_0_enumeration_is_an_array(self):
        # value rank 0 is one or more dimensions: no scalar enumeration transform, like the instance's list
        import owl2instances
        from unittest import mock
        bindings, entity = mock.Mock(), mock.Mock()
        rule = {'is_iri': True, 'datatype': [EX['ModeEnumeration']], 'contentclass': EX['ModeEnumeration']}
        with mock.patch.multiple(owl2instances, bindingsg=bindings, e=entity, g=self.graph, opcuans=OPCUA,
                                 create=True):
            for rank, scalar in ((-1, True), (0, False), (1, False), (None, True)):
                bindings.reset_mock()
                owl2instances.create_binding('urn:x', EX['var'], EX['hasMode'], dict(rule, value_rank=rank))
                self.assertEqual(bindings.enum_logic.called, scalar, rank)

    def test_interface_without_members_has_no_shape(self):
        self.shacl.create_shacl_type(EX['IEmpty'])
        self.shacl.add_superclass(EX['MyType'], EX['IEmpty'])
        self.finalize()
        self.assertIsNone(self.shacl.get_shape(EX['IEmpty']))


if __name__ == '__main__':
    unittest.main()
