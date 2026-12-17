#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

# tests/test_utils.py
import io
import sys
import os
from pathlib import Path
from urllib.parse import quote
import unittest
from unittest.mock import MagicMock, patch
from rdflib import Graph, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDFS, XSD, OWL, RDF, SH
from rdflib.collection import Collection
from lib.utils import RdfUtils, downcase_string, isNodeId, convert_to_json_type, idtype2String, extract_namespaces, \
                                get_datatype, attributename_from_type, normalize_angle_bracket_name, normalize_namespaceuri, \
                                contains_both_angle_brackets, get_typename, get_common_supertype, rdfStringToPythonBool, \
                                get_rank_dimensions, get_type_and_template, OntologyLoader, file_path_to_uri, create_list, \
                                extract_subgraph, dump_without_prefixes, get_contentclass, quote_url, merge_attributes, dump_graph, \
                                is_subclass, expand_term, rank_value_to_string, nodeId_to_iri, UARDF, used_prefixes, \
                                merge_namespaces


class TestNormalizeNamespaceUri(unittest.TestCase):
    def test_http_without_trailing_slash_or_hash(self):
        uri = "http://example.org/ns"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("http://example.org/ns/"))

    def test_http_with_trailing_slash(self):
        uri = "http://example.org/ns/"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("http://example.org/ns/"))

    def test_http_with_trailing_hash(self):
        uri = "http://example.org/ns#"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("http://example.org/ns#"))

    def test_urn_without_trailing_colon(self):
        uri = "urn:example:namespace"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("urn:example:namespace:"))

    def test_urn_with_trailing_colon(self):
        uri = "urn:example:namespace:"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("urn:example:namespace:"))

    def test_non_http_non_urn(self):
        uri = "ftp://example.org/resource"
        result = normalize_namespaceuri(uri)
        self.assertEqual(result, URIRef("ftp://example.org/resource"))
class TestIsSubclass(unittest.TestCase):
    def test_direct_subclass(self):
        graph = Graph()
        class1 = URIRef("http://example.org/A")
        class2 = URIRef("http://example.org/B")
        graph.add((class1, RDFS.subClassOf, class2))
        self.assertTrue(is_subclass(graph, class1, class2))

    def test_indirect_subclass(self):
        graph = Graph()
        class1 = URIRef("http://example.org/A")
        mid = URIRef("http://example.org/Mid")
        class2 = URIRef("http://example.org/B")
        graph.add((class1, RDFS.subClassOf, mid))
        graph.add((mid, RDFS.subClassOf, class2))
        self.assertTrue(is_subclass(graph, class1, class2))

    def test_not_subclass(self):
        graph = Graph()
        class1 = URIRef("http://example.org/A")
        class2 = URIRef("http://example.org/B")
        self.assertFalse(is_subclass(graph, class1, class2))

class TestExpandTerm(unittest.TestCase):
    def setUp(self):
        self.graph = Graph()
        self.ex_ns = Namespace("http://example.org/")
        self.foo_ns = Namespace("http://foo.org/")
        self.graph.bind("ex", self.ex_ns)
        self.graph.bind('foo', self.foo_ns)
    def test_expand_curie_known_prefix(self):
        # ex:test should expand to http://example.org/test
        # Ensure the prefix is bound before calling expand_term
        self.graph.namespace_manager.bind("ex", self.ex_ns, override=True)
        result = expand_term(self.graph, "ex:test")
        self.assertEqual(result, URIRef("http://example.org/test"))
        result = expand_term(self.graph, "ex:test")
        self.assertEqual(result, URIRef("http://example.org/test"))

    def test_expand_curie_another_prefix(self):
        # foo:bar should expand to http://foo.org/bar
        result = expand_term(self.graph, "foo:bar")
        self.assertEqual(result, URIRef("http://foo.org/bar"))

    def test_absolute_iri(self):
        # Should return as URIRef
        iri = "http://example.org/absolute"
        result = expand_term(self.graph, iri)
        self.assertEqual(result, URIRef(iri))

    def test_curie_with_colon_in_value(self):
        # ex:foo:bar should expand as a CURIE with known prefix
        result = expand_term(self.graph, "ex:foo:bar")
        self.assertEqual(result, URIRef("http://example.org/foo:bar"))

    def test_non_curie_non_iri_raises(self):
        # Should raise when not a CURIE or IRI
        with self.assertRaises(Exception):
            expand_term(self.graph, "notacurie")

class TestCreateListEmptyAndContentclassNone(unittest.TestCase):
    def setUp(self):
        self.basens = Namespace("http://example.org/base/")

    def test_create_list_empty(self):
        g = Graph()
        empty = create_list(g, [], int)
        self.assertEqual(empty, RDF.nil)

    def test_get_contentclass_no_match(self):
        g = Graph()
        result = get_contentclass(str(URIRef("http://example.org/TestClass")), "1", g, self.basens)
        self.assertIsNone(result)

class TestRdfUtilsNodeClassAndInterfaces(unittest.TestCase):
    def setUp(self):
        self.basens = Namespace("http://example.org/base/")
        self.opcuans = Namespace("http://example.org/opcua/")
        self.rdf_utils = RdfUtils(self.basens, self.opcuans)
        self.graph = Graph()
        self.node = URIRef("http://example.org/Node")

    def test_is_object_node_class(self):
        self.assertTrue(self.rdf_utils.isObjectNodeClass(UARDF['Object']))
        self.assertFalse(self.rdf_utils.isObjectNodeClass(URIRef("http://example.org/notObjectNode")))

    def test_is_object_type_node_class(self):
        self.assertTrue(self.rdf_utils.isObjectTypeNodeClass(UARDF['ObjectType']))
        self.assertFalse(self.rdf_utils.isObjectTypeNodeClass(URIRef("http://example.org/notObjectType")))

    def test_is_variable_node_class(self):
        self.assertTrue(self.rdf_utils.isVariableNodeClass(UARDF['Variable']))
        self.assertFalse(self.rdf_utils.isVariableNodeClass(URIRef("http://example.org/notVariable")))

    def test_get_interfaces_no_interface(self):
        self.assertEqual(self.rdf_utils.get_interfaces(self.graph, self.node), [])

    def test_get_interfaces_with_chain(self):
        interface_node = URIRef("http://example.org/interfaceNode")
        # Add HasInterface on node
        self.graph.add((self.node, self.opcuans['HasInterface'], interface_node))
        # Define a first interface type
        type1 = URIRef("http://example.org/InterfaceType1")
        self.graph.add((interface_node, UARDF['definesType'], type1))
        # Terminate the chain by subclassing BaseInterfaceType
        self.graph.add((type1, RDFS.subClassOf, self.opcuans['BaseInterfaceType']))
        result = self.rdf_utils.get_interfaces(self.graph, self.node)
        self.assertEqual(result, [(type1, interface_node)])

class TestUtilityFunctions(unittest.TestCase):

    def setUp(self):
        # Initialize a base namespace for tests where needed.
        self.basens = Namespace("http://example.org/base/")

    def test_file_path_to_uri_http(self):
        """Test that an HTTP URL remains unchanged when converting to a URI."""
        test_url = "http://example.org/test"
        result = file_path_to_uri(test_url)
        self.assertEqual(result, URIRef(test_url))

    def test_file_path_to_uri_local(self):
        """Test that a local file path is converted to a proper file URI."""
        test_path = "dummy_test.txt"
        expected = URIRef(Path(os.path.abspath(test_path)).as_uri())
        result = file_path_to_uri(test_path)
        self.assertEqual(result, expected)

    def test_create_list(self):
        """Test that create_list builds a proper RDF collection from a Python list."""
        graph = Graph()
        arr = ['a', 'b', 'c']
        list_start = create_list(graph, arr, str)
        col = Collection(graph, list_start)
        expected = [Literal(item) for item in arr]
        self.assertEqual(list(col), expected)

    def test_extract_subgraph_no_predicates(self):
        """Test that extract_subgraph returns all triples recursively when no predicates are provided."""
        graph = Graph()
        a = URIRef("http://example.org/A")
        b = BNode()
        graph.add((a, URIRef("http://example.org/hasChild"), b))
        graph.add((b, URIRef("http://example.org/type"), Literal("Child")))
        subg = extract_subgraph(graph, a)
        self.assertTrue((a, URIRef("http://example.org/hasChild"), b) in subg)
        self.assertTrue((b, URIRef("http://example.org/type"), Literal("Child")) in subg)

    def test_extract_subgraph_with_predicates(self):
        """Test extract_subgraph when a list of predicates is provided."""
        graph = Graph()
        a = URIRef("http://example.org/A")
        pred1 = URIRef("http://example.org/pred1")
        pred2 = URIRef("http://example.org/pred2")
        b = BNode()
        c = BNode()
        graph.add((a, pred1, b))
        graph.add((b, pred2, c))
        predicates = [pred2, pred1]
        subg = extract_subgraph(graph, a, predicates=predicates.copy())
        self.assertTrue((a, pred1, b) in subg)
        self.assertTrue((b, pred2, c) in subg)

    def test_dump_without_prefixes_turtle(self):
        """Test that dump_without_prefixes removes prefix declarations in Turtle serialization."""
        graph = Graph()
        graph.bind("base", self.basens)
        a = URIRef("http://example.org/A")
        b = URIRef("http://example.org/B")
        graph.add((a, RDF.type, b))
        dumped = dump_without_prefixes(graph, format='turtle')
        self.assertNotIn("@prefix", dumped)
        self.assertNotIn("PREFIX", dumped)
        self.assertIn("http://example.org/A", dumped)
        self.assertIn("http://example.org/B", dumped)

    def test_get_contentclass(self):
        """Test that get_contentclass returns the expected instance given a content class and value."""
        graph = Graph()
        test_type = URIRef("http://example.org/TestClass")
        instance = URIRef("http://example.org/instance")
        value_str = '"test"'
        value_node = BNode()
        graph.add((instance, RDF.type, test_type))
        graph.add((instance, self.basens['hasValueNode'], value_node))
        graph.add((value_node, self.basens['hasEnumValue'], Literal("test")))
        graph.add((value_node, self.basens['hasValueClass'], test_type))
        result = get_contentclass(str(test_type), value_str, graph, self.basens)
        self.assertEqual(result, instance)

    def test_quote_url(self):
        """Test that quote_url correctly percent-encodes a URL."""
        test_input = "http://example.org/test?query=1"
        expected = quote(test_input)
        result = quote_url(test_input)
        self.assertEqual(result, expected)

    def test_merge_attributes(self):
        """Test that merge_attributes correctly merges dictionary attributes."""
        instance = {"a": 1}
        attributes = {"b": 2, "a": 3}
        merge_attributes(instance, attributes)
        self.assertEqual(instance, {"a": 3, "b": 2})

    def test_dump_graph(self):
        """Test that dump_graph prints the triples in the graph."""
        graph = Graph()
        triple = (URIRef("http://example.org/A"), RDF.type, Literal("Test"))
        graph.add(triple)
        captured_output = io.StringIO()
        original_stdout = sys.stdout
        try:
            sys.stdout = captured_output
            dump_graph(graph)
        finally:
            sys.stdout = original_stdout
        output = captured_output.getvalue()
        self.assertIn("http://example.org/A", output)
        self.assertIn("Test", output)
class TestUtils(unittest.TestCase):

    def setUp(self):
        """Set up common test data."""
        self.basens = Namespace("http://example.org/base/")
        self.opcuans = Namespace("http://example.org/opcua/")
        self.rdf_utils = RdfUtils(self.basens, self.opcuans)
        self.graph = Graph()
        self.ns = Namespace("http://example.org/")
        self.class1 = URIRef(self.ns['Class1'])
        self.class2 = URIRef(self.ns['Class2'])
        self.node = URIRef(self.ns['Node'])
        self.shacl_rule = {}
        self.instancetype = URIRef(self.ns['InstanceType'])
        self.rdf_ns = {'base': self.basens, 'opcua': self.opcuans}

    def test_downcase_string(self):
        """Test downcasing the first character of a string."""
        self.assertEqual(downcase_string("TestString"), "testString")
        self.assertEqual(downcase_string("anotherTest"), "anotherTest")

    def test_isNodeId(self):
        """Test checking if a string is a NodeId."""
        self.assertTrue(isNodeId("i=1234"))
        self.assertTrue(isNodeId("g=abcd"))
        self.assertTrue(isNodeId("s=test"))
        self.assertFalse(isNodeId("unknown"))

    def test_convert_to_json_type(self):
        """Test converting various types to JSON compatible types."""
        self.assertEqual(convert_to_json_type("123", "integer"), 123)
        self.assertEqual(convert_to_json_type("True", "boolean"), True)
        self.assertEqual(convert_to_json_type("123.45", "number"), 123.45)
        self.assertEqual(convert_to_json_type(123, "string"), "123")

    def test_idtype2String(self):
        """Test converting id types to their string representations."""
        self.assertEqual(idtype2String(self.basens['numericID'], self.basens), 'i')
        self.assertEqual(idtype2String(self.basens['stringID'], self.basens), 's')
        self.assertEqual(idtype2String(self.basens['guidID'], self.basens), 'g')
        self.assertEqual(idtype2String(self.basens['opaqueID'], self.basens), 'b')
        self.assertEqual(idtype2String(URIRef("http://example.org/unknownID"), self.basens), 'x')

    def test_extract_namespaces(self):
        """Test extracting namespaces from an RDF graph."""
        graph = Graph()
        graph.bind("base", self.basens)
        graph.bind("opcua", self.opcuans)

        expected_namespaces = {
            "base": {
                "@id": str(self.basens),
                "@prefix": True
            },
            "opcua": {
                "@id": str(self.opcuans),
                "@prefix": True
            }
        }

        result = extract_namespaces(graph)
        
        # Filter result to only include the namespaces of interest
        filtered_result = {k: v for k, v in result.items() if k in expected_namespaces}

        self.assertEqual(filtered_result, expected_namespaces)


    def test_get_datatype(self):
        """Test retrieving a datatype from the RDF graph."""
        graph = Graph()
        node = URIRef("http://example.org/node")
        typenode = URIRef("http://example.org/typenode")
        templatenode = URIRef("http://example.org/templatenode")
        
        graph.add((typenode, self.basens['hasDatatype'], XSD.string))
        result = get_datatype(graph, node, typenode, templatenode, self.basens)
        self.assertEqual(result, XSD.string)
        
        graph.add((templatenode, self.basens['hasDatatype'], XSD.double))
        result = get_datatype(graph, node, typenode, templatenode, self.basens)
        self.assertEqual(result, XSD.double)
        graph.add((node, self.basens['hasDatatype'], XSD.boolean))
        result = get_datatype(graph, node, typenode, templatenode, self.basens)
        self.assertEqual(result, XSD.boolean)
        
        
    def test_attributename_from_type(self):
        """Test extracting attribute name from a type."""
        type_uri = "http://example.org/SomeType"
        result = attributename_from_type(type_uri)
        self.assertEqual(result, "Some")


    def test_rdfStringToPythonBool(self):
        """Test getting the default value for a datatype."""
        self.assertEqual(rdfStringToPythonBool(Literal('false')), False)
        self.assertEqual(rdfStringToPythonBool(Literal('true')), True)


    def test_normalize_angle_bracket_name(self):
        """Test normalizing a name by removing angle bracket content."""
        input_str = "example<test>123"
        result = normalize_angle_bracket_name(input_str)
        self.assertEqual(result, ("example123", "example[a-zA-Z0-9_-]+123"))

    def test_contains_both_angle_brackets(self):
        """Test checking if a string contains both angle brackets."""
        self.assertTrue(contains_both_angle_brackets("example<test>"))
        self.assertFalse(contains_both_angle_brackets("example"))

    def test_get_typename(self):
        """Test getting type name from a URL."""
        url = "http://example.org/Type#MyType"
        result = get_typename(url)
        self.assertEqual(result, "MyType")

        url = "http://example.org/Type/MyType"
        result = get_typename(url)
        self.assertEqual(result, "MyType")

    @patch.object(Graph, 'query', return_value=[(None, URIRef("http://example.org/realtype"))])
    def test_get_type(self, mock_query):
        """Test retrieving the type of a node from the RDF graph."""
        g = Graph()
        node = URIRef("http://example.org/node")

        nodeclass, realtype = self.rdf_utils.get_type(g, node)

        # Check if the nodeclass is None and realtype is as expected
        self.assertIsNone(nodeclass)
        self.assertEqual(realtype, URIRef("http://example.org/realtype"))

        mock_query.assert_called_once()


    #@patch.object(Graph, 'query', return_value=[(URIRef("http://example.org/reference"), URIRef("http://example.org/target"))])
    def test_get_all_subreferences(self):
        """Test retrieving all subreferences from the RDF graph."""
        g = Graph()
        node = URIRef("http://example.org/node")
        targetnode = URIRef("http://example.org/targetnode")
        reference = URIRef('http://example.com/reference')
        subreference = URIRef('http://example.com/subreference')
        g.add((node, subreference, targetnode))
        g.add((subreference, RDFS.subPropertyOf, reference))

        references = self.rdf_utils.get_all_subreferences(g, node, reference)
        self.assertEqual(references, [(subreference, targetnode)])

    @patch.object(Graph, 'query', return_value=[(URIRef("http://example.org/subclass"),)])
    def test_get_ignored_references(self, mock_query):
        """Test retrieving ignored references from the RDF graph."""
        g = Graph()

        ignored_references = self.rdf_utils.get_ignored_references(g)
        self.assertEqual(ignored_references, [URIRef("http://example.org/subclass")])
        mock_query.assert_called_once()


    def test_get_all_supertypes(self):
        """Test retrieving all supertypes for a given node."""
        graph = MagicMock()
        instancetype = "http://example.org/InstanceType"
        node = URIRef("http://example.org/Node")

        # Prevent real interface traversal
        self.rdf_utils.get_interfaces = MagicMock(return_value=[])

        # Case 1: Node is an instancetype definition
        graph.objects.side_effect = [
            # 1) definesType on the instance node
            iter([URIRef("http://example.org/TypeNode")]),
            # 2) subClassOf on instancetype → SuperClass
            iter([URIRef("http://example.org/SuperClass")]),
            # 3) next subClassOf on SuperClass → no further superclass
            iter([])
        ]
        graph.subjects.side_effect = [
            # subjects(definesType, SuperClass) → TypeNode
            iter([URIRef("http://example.org/TypeNode")])
        ]
        supertypes = self.rdf_utils.get_all_supertypes_and_interfaces(graph, instancetype, node)
        expected = [
            (URIRef("http://example.org/InstanceType"), URIRef("http://example.org/Node")),
            (URIRef("http://example.org/SuperClass"),    URIRef("http://example.org/TypeNode")),
        ]
        self.assertEqual(supertypes, expected)

        graph.objects.reset_mock()
        graph.subjects.reset_mock()

        # Case 2: Node is not an instancetype definition
        graph.objects.side_effect = [
            # 1) definesType on instance node → none
            iter([]),
            # 2) subClassOf on instancetype → none
            iter([])
        ]
        graph.subjects.side_effect = [
            # subjects(definesType, instancetype) → TypeNode
            iter([URIRef("http://example.org/TypeNode")])
        ]
        supertypes = self.rdf_utils.get_all_supertypes_and_interfaces(graph, instancetype, node)
        expected = [
            (None, node),
            (URIRef("http://example.org/InstanceType"), URIRef("http://example.org/TypeNode")),
        ]
        self.assertEqual(supertypes, expected)

        graph.objects.reset_mock()
        graph.subjects.reset_mock()

        # Case 3: BaseObjectType is reached immediately
        graph.objects.side_effect = [
            # 1) definesType on instance node
            iter([URIRef("http://example.org/TypeNode")]),
            # 2) subClassOf on instancetype → BaseObjectType
            iter([self.opcuans['BaseObjectType']])
        ]
        graph.subjects.side_effect = [
            # subjects(definesType, BaseObjectType) → TypeNode
            iter([URIRef("http://example.org/TypeNode")])
        ]
        supertypes = self.rdf_utils.get_all_supertypes_and_interfaces(graph, instancetype, node)
        expected = [
            (URIRef("http://example.org/InstanceType"), node),
        ]
        self.assertEqual(supertypes, expected)

        graph.objects.reset_mock()
        graph.subjects.reset_mock()

        # Case 4: BaseObjectType then no further superclass
        graph.objects.side_effect = [
            # 1) definesType on instance node
            iter([URIRef("http://example.org/TypeNode")]),
            # 2) subClassOf on instancetype → BaseObjectType
            iter([self.opcuans['BaseObjectType']]),
            # 3) any further subClassOf → none
            iter([])
        ]
        graph.subjects.side_effect = [
            # subjects(definesType, BaseObjectType) → TypeNode
            iter([URIRef("http://example.org/TypeNode")]),
            # subjects(definesType, ?) → none
            iter([])
        ]
        supertypes = self.rdf_utils.get_all_supertypes_and_interfaces(graph, instancetype, node)
        expected = [
            (URIRef("http://example.org/InstanceType"), node),
        ]
        self.assertEqual(supertypes, expected)



    @patch.object(Graph, 'query')
    def test_get_common_supertype(self, mock_query):
        """Test finding common superclass of two classes."""
        # Set up the mocked return value of the query
        mock_query.return_value = [
            {
                'commonSuperclass': URIRef("http://example.org/CommonSuperclass")
            }
        ]

        # Call the function under test
        result = get_common_supertype(self.graph, self.class1, self.class2)

        # Check if the result is as expected
        self.assertEqual(result, URIRef("http://example.org/CommonSuperclass"))
        
        # Verify that the query was called once
        mock_query.assert_called_once()

    @patch.object(Graph, 'query', side_effect=Exception("Query failed"))
    def test_get_common_supertype_query_failure(self, mock_query):
        """Test handling of an exception when query fails."""
        # Call the function under test
        result = get_common_supertype(self.graph, self.class1, self.class2)

        # Ensure the result is None when an exception occurs
        self.assertIsNone(result)

    @patch.object(Graph, 'objects')
    def test_get_modelling_rule(self, mock_objects):
        """Test retrieving the modelling rule of a node."""
        # Set up the mocked return values for objects
        mock_objects.side_effect = [
            iter([URIRef("http://example.org/ModellingNode")]),
            iter([Literal('i=80')])  # uardf:nodeId of the modelling rule (Optional)
        ]

        # Call the function under test
        is_optional, use_instance_declaration = self.rdf_utils.get_modelling_rule(self.graph, self.node, self.shacl_rule, self.instancetype)

        # Check if the results are as expected
        self.assertTrue(is_optional)
        self.assertFalse(use_instance_declaration)
        self.assertTrue(self.shacl_rule['optional'])
        self.assertFalse(self.shacl_rule['array'])
        
        mock_objects.side_effect = [
        iter([URIRef("http://example.org/ModellingNode")]),
        iter([Literal('i=78')])  # Mandatory
        ]
        # Call the function under test
        is_optional, use_instance_declaration = self.rdf_utils.get_modelling_rule(self.graph, self.node, self.shacl_rule, self.instancetype)

        # Check if the results are as expected
        self.assertFalse(is_optional)
        self.assertFalse(use_instance_declaration)
        self.assertFalse(self.shacl_rule['optional'])
        self.assertFalse(self.shacl_rule['array'])

        mock_objects.side_effect = [
        iter([URIRef("http://example.org/ModellingNode")]),
        iter([Literal('i=11510')])  # MandatoryPlaceholder
        ]
        # Call the function under test
        is_optional, use_instance_declaration = self.rdf_utils.get_modelling_rule(self.graph, self.node, self.shacl_rule, self.instancetype)

        # Check if the results are as expected
        self.assertFalse(is_optional)
        self.assertTrue(use_instance_declaration)
        self.assertFalse(self.shacl_rule['optional'])
        self.assertTrue(self.shacl_rule['array'])


        mock_objects.side_effect = [
        iter([URIRef("http://example.org/ModellingNode")]),
        iter([Literal('i=11508')])  # OptionalPlaceholder
        ]
        # Call the function under test
        is_optional, use_instance_declaration = self.rdf_utils.get_modelling_rule(self.graph, self.node, self.shacl_rule, self.instancetype)

        # Check if the results are as expected
        self.assertTrue(is_optional)
        self.assertTrue(use_instance_declaration)
        self.assertTrue(self.shacl_rule['optional'])
        self.assertTrue(self.shacl_rule['array'])

    @patch.object(Graph, 'objects', side_effect=StopIteration)
    def test_get_modelling_rule_no_modelling_node(self, mock_objects):
        """Test handling when there is no modelling node found."""
        # Call the function under test
        is_optional, use_instance_declaration = self.rdf_utils.get_modelling_rule(self.graph, self.node, self.shacl_rule, self.instancetype)

        # Ensure the default values are returned when no modelling node is found
        self.assertIsNone(is_optional)
        self.assertFalse(use_instance_declaration)
        self.assertIsNone(self.shacl_rule['optional'])
        self.assertFalse(self.shacl_rule['array'])

    def test_isNodeclass(self):
        """Test checking if a given type is recognized as a node class."""
        # The uardf node classes are identified as node classes.
        for nodeclass in ('Node', 'DataType', 'Object', 'ObjectType', 'ReferenceType', 'Variable',
                          'VariableType', 'Method', 'View'):
            self.assertTrue(self.rdf_utils.isNodeclass(UARDF[nodeclass]))
        self.assertFalse(self.rdf_utils.isNodeclass(self.opcuans['ObjectNodeClass']))

        # A type that is not in the list should return False.
        not_a_nodeclass = URIRef("http://example.org/opcua/NotANodeClass")
        self.assertFalse(self.rdf_utils.isNodeclass(not_a_nodeclass))

    def test_generate_node_id(self):
        """Entity ids: <prefix><base64url of the canonical ExpandedNodeId>, default prefix urn:uaentity:."""
        import base64

        def b64(value):
            return base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')
        graph = Graph()
        rootentity = URIRef("http://example.org/root")
        static = URIRef("http://example.org/static")
        dynamic = URIRef("http://example.org/dynamic")
        graph.add((static, UARDF['nodeId'], Literal("nsu=http://example.org/;i=12345")))
        # uardf:nodeId has no server URI, a dynamic node has it in uardf:serverUri
        graph.add((dynamic, UARDF['nodeId'], Literal("nsu=http://example.org/;s=Pump1")))
        graph.add((dynamic, UARDF['serverUri'], Literal("urn:server")))
        # default prefix
        self.assertEqual(self.rdf_utils.generate_node_id(graph, rootentity, static, None),
                         URIRef("urn:uaentity:" + b64("nsu=http://example.org/;i=12345")))
        # the server URI of a dynamic node is part of the id: no collisions between servers
        self.assertEqual(self.rdf_utils.generate_node_id(graph, rootentity, dynamic, None),
                         URIRef("urn:uaentity:" + b64("svu=urn:server;nsu=http://example.org/;s=Pump1")))
        other_server = URIRef("http://example.org/dynamic2")
        graph.add((other_server, UARDF['nodeId'], Literal("nsu=http://example.org/;s=Pump1")))
        graph.add((other_server, UARDF['serverUri'], Literal("urn:other")))
        self.assertNotEqual(self.rdf_utils.generate_node_id(graph, rootentity, other_server, None),
                            self.rdf_utils.generate_node_id(graph, rootentity, dynamic, None))
        # the prefix can be overridden
        self.assertEqual(self.rdf_utils.generate_node_id(graph, rootentity, static, "http://example.org/FullId/"),
                         URIRef("http://example.org/FullId/" + b64("nsu=http://example.org/;i=12345")))
        # the entity id differs from, but is related to the node IRI (same encoded string)
        node_iri = "http://example.org/" + b64("nsu=http://example.org/;i=12345")
        entity_id = str(self.rdf_utils.generate_node_id(graph, rootentity, static, None))
        self.assertNotEqual(entity_id, node_iri)
        self.assertEqual(entity_id.rsplit(':', 1)[1], node_iri.rsplit('/', 1)[1])
        # node without identification
        self.assertIsNone(self.rdf_utils.generate_node_id(graph, rootentity, URIRef("http://example.org/x"), None))

    def test_get_object_types_from_namespace(self):
        """Test retrieving object types from the RDF graph within a specific namespace."""
        graph = Graph()
        # Use a test entity namespace as a string.
        entity_namespace = "http://example.org/object/"
        # Create a test object whose URI starts with the given namespace.
        test_obj = URIRef("http://example.org/object/TestObject")
        # Define a custom type for this object.
        custom_type = URIRef("http://example.org/object/CustomType")
        # Add the required triple to mark the object as an instance of the OPC UA Object Node Class.
        graph.add((test_obj, RDF.type, UARDF['Object']))
        # Also, add a triple indicating the type definition of the object.
        graph.add((test_obj, UARDF['hasTypeDefinition'], custom_type))
        # Call get_object_types_from_namespace to retrieve the types.
        found_types = self.rdf_utils.get_object_types_from_namespace(graph, entity_namespace)
        # Check that a list is returned and that the custom type is among the returned types.
        self.assertIsInstance(found_types, list)
        self.assertIn(custom_type, found_types)

    def test_get_machinery_nodes(self):
        """Test retrieving machinery nodes from the RDF graph."""
        graph = Graph()
        # Create a machine folder that is an instance of opcua:FolderType.
        machine_folder = URIRef("http://example.org/machine_folder")
        graph.add((machine_folder, UARDF['hasTypeDefinition'], self.opcuans['FolderType']))
        # It is the Machines folder of the Machinery namespace (i=1001).
        graph.add((machine_folder, UARDF['nodeId'], Literal("nsu=http://opcfoundation.org/UA/Machinery/;i=1001")))
        
        # Create a machine node that is organized by the folder.
        machine = URIRef("http://example.org/machine")
        # The query uses opcua:Organizes OR opcua:HasComponent, here we use Organizes.
        graph.add((machine_folder, self.opcuans['Organizes'], machine))
        # Give the machine a type definition.
        custom_type = URIRef("http://example.org/customType")
        graph.add((machine, UARDF['hasTypeDefinition'], custom_type))

        # Call get_machinery_nodes.
        result = self.rdf_utils.get_machinery_nodes(graph)
        # Verify that the result is a list
        self.assertIsInstance(result, list)
        # The SPARQL query returns rows with two columns: machine and type.
        # Check that the tuple (machine, custom_type) is present in the result.
        self.assertIn((machine, custom_type), result)

    def test_nodeId_to_iri(self):
        # Test for numeric ID
        namespace = Namespace('http://example.com/ns1#')
        nid = '123'
        idtype = self.rdf_ns['base']['numericID']

        # Call the method to be tested
        result = nodeId_to_iri(namespace, self.basens, nid, idtype)

        # Assert that the correct IRI is returned
        expected_iri = namespace['nodei123']
        self.assertEqual(result, expected_iri)
        
        idtype = self.rdf_ns['base']['stringID']
        nid = 'teststring'
        result = nodeId_to_iri(namespace, self.basens, nid, idtype)
        expected_iri = namespace['nodesteststring']
        self.assertEqual(result, expected_iri)

        idtype = self.rdf_ns['base']['guidID']
        nid = '123-123-uuid'
        result = nodeId_to_iri(namespace, self.basens, nid, idtype)
        expected_iri = namespace['nodeg123-123-uuid']
        self.assertEqual(result, expected_iri)
        
        idtype = self.rdf_ns['base']['opaqueID']
        nid = 'opaque'
        result = nodeId_to_iri(namespace, self.basens, nid, idtype)
        expected_iri = namespace['nodebopaque']
        self.assertEqual(result, expected_iri)

        # Case: when there is an additional id but this is no IRI
        idtype = self.rdf_ns['base']['stringID']
        nid = 'teststring'
        result = nodeId_to_iri(namespace, self.basens, nid, idtype, 'testID:', True)
        expected_iri = namespace['testID:nodesteststring']
        self.assertEqual(result, expected_iri)

        # Case: additional id but this is full IRI and it is root-ns
        idtype = self.rdf_ns['base']['stringID']
        nid = 'teststring'
        result = nodeId_to_iri(namespace, self.basens, nid, idtype, "https://fulliri:", True)
        expected_iri = URIRef('https://fulliri:nodesteststring')
        self.assertEqual(result, expected_iri)

class TestGetRankDimensions(unittest.TestCase):

    def setUp(self):
        # Create a fresh graph and define namespaces.
        self.graph = Graph()
        self.basens = Namespace('http://example.org/base/')
        self.opcuans = Namespace('http://example.org/opcua/')
        # Define nodes for testing.
        self.node = URIRef('http://example.org/node')
        self.typenode = URIRef('http://example.org/type')
        self.templatenode = URIRef('http://example.org/template')

    def test_rank_from_node(self):
        """When the node has its own values, those are returned."""
        self.graph.add((self.node, self.basens['hasValueRank'], Literal(10)))
        self.graph.add((self.node, self.basens['hasArrayDimensions'], Literal(3)))
        # Even if type or template have values, the node's values take precedence.
        self.graph.add((self.typenode, self.basens['hasValueRank'], Literal(30)))
        self.graph.add((self.templatenode, self.basens['hasValueRank'], Literal(20)))
        result = get_rank_dimensions(self.graph, self.node, self.typenode, self.templatenode,
                                     self.basens, self.opcuans)
        self.assertEqual(result, (Literal(10), Literal(3)))

    def test_rank_from_template(self):
        """When the node is missing values but the template provides them, the template values are used."""
        # Do not add triples to self.node.
        self.graph.add((self.templatenode, self.basens['hasValueRank'], Literal(20)))
        self.graph.add((self.templatenode, self.basens['hasArrayDimensions'], Literal(5)))
        result = get_rank_dimensions(self.graph, self.node, self.typenode, self.templatenode,
                                     self.basens, self.opcuans)
        self.assertEqual(result, (Literal(20), Literal(5)))

    def test_rank_from_type(self):
        """When neither node nor template provide values but the type does, the type values are used."""
        # Do not add any triples to self.node or a template.
        self.graph.add((self.typenode, self.basens['hasValueRank'], Literal(30)))
        self.graph.add((self.typenode, self.basens['hasArrayDimensions'], Literal(7)))
        result = get_rank_dimensions(self.graph, self.node, self.typenode, None,
                                     self.basens, self.opcuans)
        self.assertEqual(result, (Literal(30), Literal(7)))

    def test_default_value(self):
        """
        When no value_rank is provided by node, template, or type,
        value_rank defaults to Literal(-1) and array_dimensions remains None.
        """
        result = get_rank_dimensions(self.graph, self.node, None, None,
                                     self.basens, self.opcuans)
        self.assertEqual(result, (Literal(-1), None))

class TestGetTypeAndTemplate(unittest.TestCase):

    def setUp(self):
        # Create a graph and define our namespaces.
        self.graph = Graph()
        self.basens = Namespace("http://example.org/base/")
        self.opcuans = Namespace("http://example.org/opcua/")
        # Define the node and its parent.
        self.node = URIRef("http://example.org/node")
        self.parentnode = URIRef("http://example.org/parent")
        # For the query to match, node must have a browse name.
        self.graph.add((self.node, UARDF['name'], Literal("browse1")))
        # And node must have a type definition.
        self.vartype = URIRef("http://example.org/vartype")
        self.graph.add((self.node, UARDF['hasTypeDefinition'], self.vartype))
        # Parent must have a type definition.
        self.parenttype = URIRef("http://example.org/parenttype")
        self.graph.add((self.parentnode, UARDF['hasTypeDefinition'], self.parenttype))
        # For the node type: add a triple linking vartypenode to vartype.
        self.vartypenode = URIRef("http://example.org/vartypenode")
        self.graph.add((self.vartypenode, UARDF['definesType'], self.vartype))
        # For the parent type: add a triple linking parenttypenode to parenttype.
        self.parenttypenode = URIRef("http://example.org/parenttypenode")
        self.graph.add((self.parenttypenode, UARDF['definesType'], self.parenttype))

    def add_bridge(self, subject, bridge, target):
        """subject reaches target through the semantic bridge `bridge` (as nodeset2owl writes it)."""
        self.graph.add((bridge, RDFS.subPropertyOf, UARDF['semanticBridgeReferenceType']))
        self.graph.add((subject, bridge, target))

    def test_get_type_and_template_with_template(self):
        """Test that get_type_and_template returns both vartypenode and templatenode when available."""
        # The template is a component of the parent type, reached through the node's semantic bridge.
        templatenode = URIRef("http://example.org/templatenode")
        self.graph.add((self.parenttypenode, self.opcuans['HasComponent'], templatenode))
        bridge = URIRef("http://example.org/A/hasbrowse1")
        self.add_bridge(self.parenttypenode, bridge, templatenode)
        self.add_bridge(self.parentnode, bridge, self.node)

        typenode, returned_templatenode = get_type_and_template(
            self.graph, self.node, self.parentnode, self.basens, self.opcuans
        )
        self.assertEqual(typenode, self.vartypenode)
        self.assertEqual(returned_templatenode, templatenode)

    def test_get_type_and_template_ignores_a_template_of_another_namespace(self):
        """The same name in another namespace is another BrowseName (another bridge), so no template."""
        templatenode = URIRef("http://example.org/templatenode")
        self.graph.add((self.parenttypenode, self.opcuans['HasComponent'], templatenode))
        self.graph.add((templatenode, UARDF['name'], Literal("browse1")))
        self.add_bridge(self.parenttypenode, URIRef("http://example.org/A/hasbrowse1"), templatenode)
        self.add_bridge(self.parentnode, URIRef("http://example.org/B/hasbrowse1"), self.node)

        typenode, returned_templatenode = get_type_and_template(
            self.graph, self.node, self.parentnode, self.basens, self.opcuans
        )
        self.assertEqual(typenode, self.vartypenode)
        self.assertIsNone(returned_templatenode)

    def test_get_type_and_template_follows_the_normalized_namespace(self):
        """Nodesets may spell a namespace URI with or without its trailing '/'; the bridge is built from the
        normalized URI, so the template is found although the raw browse names differ."""
        templatenode = URIRef("http://example.org/templatenode")
        self.graph.add((self.parenttypenode, self.opcuans['HasComponent'], templatenode))
        self.graph.add((templatenode, UARDF['browseName'], Literal("nsu=http://example.org/A;browse1")))
        self.graph.add((self.node, UARDF['browseName'], Literal("nsu=http://example.org/A/;browse1")))
        bridge = URIRef("http://example.org/A/hasbrowse1")
        self.add_bridge(self.parenttypenode, bridge, templatenode)
        self.add_bridge(self.parentnode, bridge, self.node)

        _, returned_templatenode = get_type_and_template(
            self.graph, self.node, self.parentnode, self.basens, self.opcuans
        )
        self.assertEqual(returned_templatenode, templatenode)

    def test_get_type_and_template_without_template(self):
        """Test that get_type_and_template returns vartypenode and None when template is absent."""
        typenode, templatenode = get_type_and_template(
            self.graph, self.node, self.parentnode, self.basens, self.opcuans
        )
        self.assertEqual(typenode, self.vartypenode)
        self.assertIsNone(templatenode)

    def test_get_type_and_template_no_result(self):
        """Test that get_type_and_template returns (None, None) when the required triples are missing."""
        # Create an empty graph so the query returns no results.
        empty_graph = Graph()
        typenode, templatenode = get_type_and_template(
            empty_graph, self.node, self.parentnode, self.basens, self.opcuans
        )
        self.assertIsNone(typenode)
        self.assertIsNone(templatenode)
# A fake parse function to simulate ontology content.
def fake_parse(self, source, *args, **kwargs):
    """
    Depending on the source (a string), add triples to the graph.
    
    - For "ont1": adds an ontology triple for ont1 and an owl:imports triple for "ont2".
    - For "ont2": adds an ontology triple for ont2.
    - For "ont3": simulates an ontology without an explicit ontology IRI.
    """
    if str(source) == "ont1":
        # Simulate an ontology with IRI http://example.org/ont1 that imports ont2.
        self.add((URIRef("http://example.org/ont1"), RDF.type, OWL.Ontology))
        self.add((URIRef("http://example.org/ont1"), OWL.imports, Literal("ont2")))
    elif str(source) == "ont2":
        # Simulate an ontology with IRI http://example.org/ont2.
        self.add((URIRef("http://example.org/ont2"), RDF.type, OWL.Ontology))
    elif source == "ont3":
        # Simulate an ontology that does not define an owl:Ontology triple.
        pass

class TestOntologyLoader(unittest.TestCase):

    def setUp(self):
        # We create a fresh loader in each test.
        self.loader = OntologyLoader(verbose=False)

    def test_get_graph_initially_empty(self):
        """Test that get_graph returns an empty graph on initialization."""
        self.assertEqual(len(self.loader.get_graph()), 0)
    
    def test_load_ontology_simple(self):
        """Test that load_ontology loads a simple ontology (ont1) correctly."""
        with patch('rdflib.Graph.parse', new=fake_parse):
            self.loader.load_ontology("ont1")
            # "ont1" should be marked as visited.
            self.assertIn("ont1", self.loader.visited_files)
            # The ontology IRI (http://example.org/ont1) should be in loaded_ontologies.
            self.assertIn("http://example.org/ont1", self.loader.loaded_ontologies)
            # The main graph should now contain the ontology triple for ont1.
            self.assertIn(
                (URIRef("http://example.org/ont1"), RDF.type, OWL.Ontology),
                self.loader.get_graph()
            )

    def test_recursive_import(self):
        """Test that load_ontology loads imported ontologies recursively."""
        with patch('rdflib.Graph.parse', new=fake_parse):
            self.loader.load_ontology("ont1")
            # ont1 imports ont2, so both should be visited.
            self.assertIn("ont1", self.loader.visited_files)
            self.assertIn("ont2", self.loader.visited_files)
            # And both ontology IRIs should be registered.
            self.assertIn("http://example.org/ont1", self.loader.loaded_ontologies)
            # Check that ont2's triple is present.
            self.assertIn(
                (URIRef("http://example.org/ont2"), RDF.type, OWL.Ontology),
                self.loader.get_graph()
            )

    def test_prevent_duplicate_loading(self):
        """Test that an ontology is not loaded twice."""
        with patch('rdflib.Graph.parse', new=fake_parse):
            self.loader.load_ontology("ont1")
            visited_initial = set(self.loader.visited_files)
            loaded_initial = set(self.loader.loaded_ontologies)
            # Calling load_ontology with the same source should have no effect.
            self.loader.load_ontology("ont1")
            self.assertEqual(self.loader.visited_files, visited_initial)
            self.assertEqual(self.loader.loaded_ontologies, loaded_initial)

    def test_init_imports(self):
        """Test that init_imports loads multiple ontologies."""
        with patch('rdflib.Graph.parse', new=fake_parse):
            # Provide a list of ontology sources.
            self.loader.init_imports(["ont1", "ont3"])
            # Both should be marked as visited.
            self.assertIn("ont1", self.loader.visited_files)
            self.assertIn("ont3", self.loader.visited_files)
            # For ont1, the IRI is from its triple.
            self.assertIn("http://example.org/ont1", self.loader.loaded_ontologies)
            # For ont3, no owl:Ontology triple is added, so fallback uses the source string.
            self.assertIn("ont3", self.loader.loaded_ontologies)
            # Also, ont1 recursively loads ont2.
            self.assertIn("ont2", self.loader.visited_files)
            self.assertIn("http://example.org/ont2", self.loader.loaded_ontologies)

    def test_verbose_print(self):
        """Test that verbose mode prints the expected output during loading."""
        with patch('rdflib.Graph.parse', new=fake_parse):
            with patch('builtins.print') as mock_print:
                loader_verbose = OntologyLoader(verbose=True)
                loader_verbose.load_ontology("ont1")
                # Expect a print call with a message containing the ontology IRI and source.
                mock_print.assert_called_with(
                   'Importing http://example.org/ont2 from url ont2.'
                )

class TestRankValueToString(unittest.TestCase):
    def test_scalar_or_one_dimension(self):
        self.assertEqual(rank_value_to_string(-3), 'ScalarOrOneDimension')
        self.assertEqual(rank_value_to_string('-3'), 'ScalarOrOneDimension')

    def test_any(self):
        self.assertEqual(rank_value_to_string(-2), 'Any')
        self.assertEqual(rank_value_to_string('-2'), 'Any')

    def test_scalar(self):
        self.assertEqual(rank_value_to_string(-1), 'Scalar')
        self.assertEqual(rank_value_to_string('-1'), 'Scalar')

    def test_one_or_more_dimensions(self):
        self.assertEqual(rank_value_to_string(0), 'OneOrMoreDimensions')
        self.assertEqual(rank_value_to_string('0'), 'OneOrMoreDimensions')

    def test_one_dimension(self):
        self.assertEqual(rank_value_to_string(1), 'OneDimension')
        self.assertEqual(rank_value_to_string('1'), 'OneDimension')

    def test_n_dimensions(self):
        self.assertEqual(rank_value_to_string(2), '2Dimensions')
        self.assertEqual(rank_value_to_string('3'), '3Dimensions')
        self.assertEqual(rank_value_to_string(10), '10Dimensions')

    def test_unknown_rank(self):
        self.assertEqual(rank_value_to_string(-99), 'UnknownRank')
        self.assertEqual(rank_value_to_string('-99'), 'UnknownRank')


class TestUsedPrefixes(unittest.TestCase):
    def test_prefixes_of_keys_types_and_values(self):
        namespaces = {p: {'@id': f'http://example.org/{p}/', '@prefix': True}
                      for p in ('devices', 'test', 'unused', 'http')}
        instances = [{
            'id': 'urn:x:1',
            'type': 'test:AlphaType',
            'devices:hasIdentification': [{'type': 'Relationship', 'object': 'urn:x:2'}],
            'test:hasState': {'type': 'Property', 'value': {'@id': 'devices:Running'}},
            'http://example.org/full/hasName': {'type': 'Property', 'value': 'not:aprefix'},
        }]
        result = used_prefixes(instances, namespaces)
        self.assertEqual(list(result), ['devices', 'test'])
        self.assertEqual(result['devices'], namespaces['devices'])

    def test_nothing_used(self):
        self.assertEqual(used_prefixes([], {'a': {}}), {})


def prefix_entry(iri):
    return {'@id': iri, '@prefix': True}


class TestMergeNamespaces(unittest.TestCase):
    """The context of a package: one prefix per namespace (gh-1001), generated ns<N> prefixes of rdflib only
    where no other prefix names the namespace, and never two namespaces under one prefix (#1226)."""
    M = 'http://opcfoundation.org/UA/Machinery/'
    A = 'http://example.org/a/'
    B = 'http://example.org/b/'
    C = 'http://example.org/c/'

    def test_a_generated_prefix_goes_when_another_prefix_names_the_namespace(self):
        result = merge_namespaces({'machinery': prefix_entry(self.M)},
                                  {'ns11': prefix_entry(self.M), 'sh': prefix_entry(str(SH))})
        self.assertEqual(result, {'machinery': prefix_entry(self.M), 'sh': prefix_entry(str(SH))})

    def test_two_proper_prefixes_of_one_namespace_both_stay(self):
        # di and devices for DI: intended since gh-1001
        di = 'http://opcfoundation.org/UA/DI/'
        result = merge_namespaces({'di': prefix_entry(di)}, {}, {'devices': prefix_entry(di)})
        self.assertEqual(result, {'di': prefix_entry(di), 'devices': prefix_entry(di)})

    def test_a_generated_prefix_stays_when_it_is_the_only_name(self):
        self.assertEqual(merge_namespaces({}, {'ns3': prefix_entry(self.A)}), {'ns3': prefix_entry(self.A)})

    def test_one_namespace_under_two_generated_prefixes_keeps_the_lowest(self):
        result = merge_namespaces({'ns4': prefix_entry(self.A)}, {'ns2': prefix_entry(self.A)})
        self.assertEqual(result, {'ns2': prefix_entry(self.A)})

    def test_a_generated_prefix_of_two_namespaces_gives_the_second_a_fresh_name(self):
        # Each graph numbers its generated prefixes from 1. The lower IRI keeps the name, the other one gets
        # the lowest unused number, whatever order the graphs come in.
        forward = merge_namespaces({'ns1': prefix_entry(self.B)}, {'ns1': prefix_entry(self.A)})
        backward = merge_namespaces({'ns1': prefix_entry(self.A)}, {'ns1': prefix_entry(self.B)})
        self.assertEqual(forward, {'ns1': prefix_entry(self.A), 'ns2': prefix_entry(self.B)})
        self.assertEqual(backward, forward)

    def test_the_fresh_name_skips_the_prefixes_in_use(self):
        result = merge_namespaces({'ns1': prefix_entry(self.A), 'ns2': prefix_entry(self.C)},
                                  {'ns1': prefix_entry(self.B)})
        self.assertEqual(result, {'ns1': prefix_entry(self.A), 'ns2': prefix_entry(self.C),
                                  'ns3': prefix_entry(self.B)})

    def test_only_ns_and_digits_is_a_generated_prefix(self):
        result = merge_namespaces({'nsx': prefix_entry(self.A), 'ns': prefix_entry(self.A)},
                                  {'ns1': prefix_entry(self.A)})
        self.assertEqual(result, {'nsx': prefix_entry(self.A), 'ns': prefix_entry(self.A)})

    def test_a_later_map_wins_for_a_proper_prefix(self):
        # as the dictionary merge did before
        result = merge_namespaces({'test': prefix_entry(self.A)}, {'test': prefix_entry(self.B)})
        self.assertEqual(result, {'test': prefix_entry(self.B)})


if __name__ == "__main__":
    unittest.main()


class TestRdfUtilsAddedChildren(unittest.TestCase):
    """Members an instance declaration adds beyond the type (and supertypes) of the declared child."""
    def setUp(self):
        self.basens = Namespace("http://example.org/base/")
        self.opcuans = Namespace("http://example.org/opcua/")
        self.rdf_utils = RdfUtils(self.basens, self.opcuans)
        self.ex = Namespace("http://example.org/")
        g = self.graph = Graph()
        g.add((self.opcuans['HasComponent'], RDFS.subPropertyOf, self.opcuans['HasChild']))
        # ChildType (own member Own) is a subtype of SuperType (member Inherited)
        g.add((self.ex.ChildType, RDFS.subClassOf, self.ex.SuperType))
        g.add((self.ex.SuperType, RDFS.subClassOf, self.opcuans['BaseObjectType']))
        g.add((self.ex.childTypeNode, UARDF['definesType'], self.ex.ChildType))
        g.add((self.ex.superTypeNode, UARDF['definesType'], self.ex.SuperType))
        self._child(self.ex.childTypeNode, self.ex.typeOwn, 'Own')
        self._child(self.ex.superTypeNode, self.ex.typeInherited, 'Inherited')

    def _child(self, parent, child, name, rule=True, method=False):
        self.graph.add((parent, self.opcuans['HasComponent'], child))
        self.graph.add((child, UARDF['browseName'], Literal(f'nsu=http://example.org/;{name}')))
        if rule:
            self.graph.add((child, self.opcuans['HasModellingRule'], self.ex.mandatory))
        if method:
            self.graph.add((child, RDF.type, UARDF['Method']))

    def test_declared_and_inherited_members_are_no_additions(self):
        self._child(self.ex.declaration, self.ex.declOwn, 'Own')
        self._child(self.ex.declaration, self.ex.declInherited, 'Inherited')
        self.assertEqual(self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.ChildType), [])

    def test_added_member_is_found(self):
        self._child(self.ex.declaration, self.ex.declOwn, 'Own')
        self._child(self.ex.declaration, self.ex.declAdded, 'Added')
        added = self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.ChildType)
        self.assertEqual(added, [(self.opcuans['HasComponent'], self.ex.declAdded)])

    def test_children_without_modelling_rule_and_methods_are_not_counted(self):
        self._child(self.ex.declaration, self.ex.declNoRule, 'NoRule', rule=False)
        self._child(self.ex.declaration, self.ex.declMethod, 'DoIt', method=True)
        self.assertEqual(self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.ChildType), [])

    def test_ignored_references_are_not_counted(self):
        self.graph.add((self.opcuans['HasProperty'], RDFS.subPropertyOf, self.opcuans['HasChild']))
        self.graph.add((self.ex.declaration, self.opcuans['HasProperty'], self.ex.declProp))
        self.graph.add((self.ex.declProp, UARDF['browseName'], Literal('nsu=http://example.org/;Prop')))
        self.graph.add((self.ex.declProp, self.opcuans['HasModellingRule'], self.ex.mandatory))
        added = self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.ChildType,
                                                  [self.opcuans['HasProperty']])
        self.assertEqual(added, [])
        self.assertEqual(len(self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.ChildType)), 1)

    def test_unknown_type_counts_every_member_as_added(self):
        self._child(self.ex.declaration, self.ex.declAdded, 'Added')
        added = self.rdf_utils.get_added_children(self.graph, self.ex.declaration, self.ex.UnknownType)
        self.assertEqual(added, [(self.opcuans['HasComponent'], self.ex.declAdded)])
