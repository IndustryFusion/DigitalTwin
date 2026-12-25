#
# Copyright (c) 2024 Intel Corporation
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

import os
import re
from difflib import SequenceMatcher
from urllib.parse import urlparse
from rdflib import Graph, Namespace, Literal, URIRef, BNode
from rdflib.namespace import RDF, RDFS, SH, split_uri
from rdflib.collection import Collection
from rdflib.compare import isomorphic
from pyshacl import validate
import lib.utils as utils
from lib.jsonld import JsonLd
from functools import reduce
import operator
from lib.utils import NGSILD, print_warning


class Shacl:
    def __init__(self, data_graph, namespace_prefix, basens, opcuans, value_rank_subshapes_enabled=False):
        self.shaclg = Graph()
        self.shacl_namespace = Namespace(f'{namespace_prefix}shacl/')
        self.shaclg.bind('shacl', self.shacl_namespace)
        self.shaclg.bind('sh', SH)
        self.ngsildns = NGSILD
        self.shaclg.bind('ngsi-ld', self.ngsildns)
        self.basens = basens
        self.opcuans = opcuans
        self.data_graph = data_graph
        self.value_rank_subshapes_enabled = value_rank_subshapes_enabled
        # class -> its direct superclasses whose shapes hold its inherited members: the interfaces it implements,
        # then its supertype. What those inherit is resolved when asked (shape_classes), so that a class
        # recorded while its superclass is still being scanned sees the superclass's complete hierarchy. A shape
        # holds only the declarations of its own class; the shapes of the superclasses apply to its instances
        # through rdfs:subClassOf.
        self.superclasses = {}

    def add_superclass(self, targetclass, superclass):
        """Record that the shape of `superclass` holds inherited members of `targetclass`."""
        known = self.superclasses.setdefault(URIRef(targetclass), [])
        if URIRef(superclass) not in known and URIRef(superclass) != URIRef(targetclass):
            known.append(URIRef(superclass))

    def shape_classes(self, targetclass):
        """The classes whose shapes hold the members of `targetclass`: the class itself, then its superclasses,
        nearest first, so that a declaration of the class wins over the one it overrides."""
        if targetclass is None:
            return [None]
        result, seen = [], set()

        def walk(cls):
            if cls in seen:
                return
            seen.add(cls)
            result.append(cls)
            for superclass in self.superclasses.get(cls, []):
                walk(superclass)
        walk(URIRef(targetclass))
        return result

    def get_shape(self, targetclass):
        """The shape with sh:targetClass `targetclass`, or None."""
        return next(self.shaclg.subjects(SH.targetClass, URIRef(targetclass)), None)

    def type_has_own_rules(self, targetclass):
        """Whether the shape of `targetclass` itself holds a property (rule)."""
        shape = self.get_shape(targetclass)
        return shape is not None and next(self.shaclg.objects(shape, SH.property), None) is not None

    def _closure(self, node):
        """The triples of `node` and of the blank nodes it reaches: the whole of a property shape."""
        triples, pending, seen = [], [node], set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            for _, p, o in self.shaclg.triples((current, None, None)):
                triples.append((current, p, o))
                if isinstance(o, BNode):
                    pending.append(o)
        return triples

    def same_property(self, property1, property2):
        """Whether two property shapes say the same: equal up to the names of their blank nodes."""
        root = URIRef('urn:owl2instances:property')
        graphs = []
        for property in (property1, property2):
            graph = Graph()
            for s, p, o in self._closure(property):
                graph.add((root if s == property else s, p, root if o == property else o))
            graphs.append(graph)
        return isomorphic(graphs[0], graphs[1])

    def remove_property(self, shape, property):
        """Remove the property shape `property` of `shape`, with its blank nodes."""
        self.shaclg.remove((shape, SH.property, property))
        for triple in self._closure(property):
            self.shaclg.remove(triple)

    def remove_shape(self, shape):
        """Remove a node shape which holds no property."""
        self.shaclg.remove((shape, None, None))

    def create_shacl_type(self, targetclass):
        name = self.get_typename(targetclass) + 'Shape'
        shapename = self.shacl_namespace[name]
        self.shaclg.add((shapename, RDF.type, SH.NodeShape))
        self.shaclg.add((shapename, SH.targetClass, URIRef(targetclass)))
        return shapename

    def get_declaration_shape_name(self, declaring_type, declaration_name):
        """Deterministic IRI of the shape for the members an instance declaration adds: named after the
        type that declares it and the declaration's browse name."""
        name = re.sub(r'[^A-Za-z0-9_-]', '_', str(declaration_name))
        return self.shacl_namespace[f'{self.get_typename(declaring_type)}_{name}DeclarationShape']

    def create_declaration_shape(self, shapename):
        """Create the node shape for an instance declaration's additions. It has no target: it applies
        only where a relationship's object refers to it (sh:node).

        Returns:
            bool: True if the shape was created now, False if it existed already
        """
        if (shapename, RDF.type, SH.NodeShape) in self.shaclg:
            return False
        self.shaclg.add((shapename, RDF.type, SH.NodeShape))
        return True

    def remove_empty_declaration_shape(self, shapename):
        """Drop a declaration shape none of whose members gave a constraint, and say whether it was dropped.

        Additions whose type has no rules (an object of a type without members, a variable that is not
        checked) give no property. An empty node shape constrains nothing, and shacl2flink refuses a
        node shape on a relationship's object that produced no constraint."""
        if (shapename, SH.property, None) in self.shaclg:
            return False
        self.shaclg.remove((shapename, None, None))
        return True

    def add_node_to_relationship(self, property, shapename):
        """Apply a node shape to the object of the relationship described by `property`."""
        for subproperty in self.shaclg.objects(property, SH.property):
            if (subproperty, SH.path, self.ngsildns['hasObject']) in self.shaclg:
                self.shaclg.add((subproperty, SH['node'], shapename))
                return True
        return False

    def get_declaration_shape(self, targetclass, attributename):
        """The declaration shape applied to the object of the relationship `attributename` in the shape
        of `targetclass`, or None."""
        property = self._get_property(targetclass, attributename)
        if property is None:
            return None
        for subproperty in self.shaclg.objects(property, SH.property):
            if (subproperty, SH.path, self.ngsildns['hasObject']) in self.shaclg:
                return next(self.shaclg.objects(subproperty, SH['node']), None)
        return None

    def create_shacl_property_name(self, value_rank, array_dimensions, datatype, contentclass=None):
        """
        Generates a SHACL property name (as a URIRef) based on the provided value rank, array dimensions, and datatype.

        Args:
            value_rank (int): The value rank indicating the dimensionality of the value (e.g., scalar, array).
            array_dimensions (RDF Collection): The dimensions of the array.
            datatype (str or list): The datatype URI or a list containing the datatype URI.

        Returns:
            rdflib.term.URIRef: The generated SHACL property name as a URIRef within the SHACL namespace.

        Notes:
            - If `array_dimensions` is a RDF collection, its elements are joined with underscores and appended
              to the name.
            - If `datatype` is a list, only the first element is used.
            - The property name is constructed in the format:
              'ValueRankShape_{value_rank_name}_{datatype_name}_{array_dimensions}'
        """
        # Create a string by joining all elements with "_"
        array_dim = utils.collection_to_list(array_dimensions, self.data_graph)
        if isinstance(array_dim, list) and len(array_dim) > 0:
            array_dim_str = f'_{reduce(operator.mul, array_dim)}'
        else:
            array_dim_str = ""
        if isinstance(datatype, list):
            datatype = datatype[0]
        if datatype is not None:
            _, datatype_name = split_uri(datatype)
        else:
            datatype_name = "None"
        if contentclass is not None and datatype_name == "enumeration":
            datatype_name += f'_{self.get_typename(contentclass)}'
        value_rank_name = utils.rank_value_to_string(value_rank)
        name = f'ValueRankShape_{value_rank_name}_{datatype_name}{array_dim_str}'
        shapename = self.shacl_namespace[name]
        return shapename

    def get_array_validation_shape(self, datatype, pattern, value_rank, array_dimensions):
        """Create Shape for Array
           Example: "@list": [1] is translated to RDF like a linked list:
                     _:b0 rdf:first 1 ;
                     rdf:rest rdf:nil .
                     So the corresponding SHACL expression is
                    [
                      sh:property [ sh:or ( [ sh:datatype xsd:integer ] ) ;
                        sh:path ( [ sh:zeroOrMorePath rdf:rest ] rdf:first ) ] ]
        Args:
            datatype (_type_): _description_
            pattern (_type_): _description_
            value_rank (_type_): _description_
            array_dimensions (_type_): _description_

        Returns:
            _type_: _description_
        """
        property_shape = utils.new_bnode()
        zero_or_more_node = utils.new_bnode()
        self.shaclg.add((zero_or_more_node, SH.zeroOrMorePath, RDF.rest))
        path_list_head = utils.new_bnode()
        # The list items: first element is zero_or_more_node, second is rdf:first.
        items = [zero_or_more_node, RDF.first]
        Collection(self.shaclg, path_list_head, items)
        self.shaclg.add((property_shape, SH.path, path_list_head))
        if datatype is not None:
            shapes = self.create_datatype_shapes(datatype)
            tuples = self.shacl_or(shapes)
            self.shacl_add_to_shape(property_shape, tuples)
        if pattern is not None:
            self.shaclg.add((property_shape, SH.pattern, Literal(pattern)))
        array_length = None
        if array_dimensions is not None:
            ad = Collection(self.data_graph, array_dimensions)
            if len(ad) > 0:
                array_length = reduce(operator.mul, (item.toPython() for item in ad), 1)
        if array_length is not None and array_length > 0:
            # self.shaclg.add((property_shape, SH.minCount, Literal(array_length)))
            # minCount does not do what you think. SHACL 1.1 treats list as sets
            # so e.g. [1, 2, 1] has only 2 elements ...
            # We have to wait for SHACL 1.2 which provides an explicit list semantics
            # Until then, we will leave this comment in to remember that sh:minCount has been
            # commented out on purpose.
            self.shaclg.add((property_shape, SH.maxCount, Literal(array_length)))
        property_node_array = []
        property_node = utils.new_bnode()
        self.shaclg.add((property_node, SH.property, property_shape))
        self.shaclg.add((property_node, SH.nodeKind, SH.BlankNode))
        property_node_array.append(property_node)
        if array_length is None or array_length == 0:
            property_node = utils.new_bnode()
            self.shaclg.add((property_node, SH.hasValue, RDF.nil))
            property_node_array.append(property_node)
        return property_node_array

    def get_array_validation_shape_for_iri(self, contentclass, array_dimensions):
        """Create Shape for IRI Array
           Example: "@list": [test:iri ] is translated to RDF like a linked list:
                     _:b0 rdf:first test:iri ;
                     rdf:rest rdf:nil .
                     So the corresponding SHACL expression is
                    [
                      sh:property [ sh:or ( [ sh:class <class> ] ) ;
                        sh:path ( [ sh:zeroOrMorePath rdf:rest ] rdf:first ) ] ]
        Args:
            contnetclass (URIRef): class of the IRI
            array_dimensions (list(int)): array values from opcua

        Returns:
            URIRef: SHACL shape
        """
        property_shape = utils.new_bnode()
        zero_or_more_node = utils.new_bnode()
        self.shaclg.add((zero_or_more_node, SH.zeroOrMorePath, RDF.rest))
        path_list_head = utils.new_bnode()
        # The list items: first element is zero_or_more_node, second is rdf:first.
        items = [zero_or_more_node, RDF.first]
        Collection(self.shaclg, path_list_head, items)
        self.shaclg.add((property_shape, SH.path, path_list_head))
        self.shaclg.add((property_shape, SH['class'], contentclass))

        array_length = None
        if array_dimensions is not None:
            ad = Collection(self.data_graph, array_dimensions)
            if len(ad) > 0:
                array_length = reduce(operator.mul, (item.toPython() for item in ad), 1)
        if array_length is not None and array_length > 0:
            # self.shaclg.add((property_shape, SH.minCount, Literal(array_length)))
            # minCount does not do what you think. SHACL 1.1 treats list as sets
            # so e.g. [1, 2, 1] has only 2 elements ...
            # We have to wait for SHACL 1.2 which provides an explicit list semantics
            # Until then, we will leave this comment in to remember that sh:minCount has been
            # commented out on purpose.
            self.shaclg.add((property_shape, SH.maxCount, Literal(array_length)))
        property_node_array = []
        property_node = utils.new_bnode()
        self.shaclg.add((property_node, SH.property, property_shape))
        self.shaclg.add((property_node, SH.nodeKind, SH.BlankNode))
        property_node_array.append(property_node)
        if array_length is None or array_length == 0:
            property_node = utils.new_bnode()
            self.shaclg.add((property_node, SH.hasValue, RDF.nil))
            property_node_array.append(property_node)
        return property_node_array

    def create_shacl_property(self,
                              shapename,
                              path,
                              optional,
                              is_array,
                              is_property,
                              is_iri,
                              contentclass,
                              datatype,
                              is_subcomponent=False,
                              placeholder_pattern=None,
                              pattern=None,
                              value_rank=-1,
                              array_dimensions=None,
                              reftype=None,
                              maxCount=1
                              ):
        if optional is None:
            # No modeeling rule provided
            # So igore the property
            return None
        property = utils.new_bnode()
        minCount = 1
        if optional:
            minCount = 0
        self.shaclg.add((shapename, SH.property, property))
        self.shaclg.add((property, SH.path, path))
        self.shaclg.add((property, SH.nodeKind, SH.BlankNode))
        self.shaclg.add((property, SH.minCount, Literal(minCount)))
        if reftype is not None:
            self.shaclg.add((property, self.basens['hasReferenceType'], reftype))
        if not is_array and maxCount is not None:
            self.shaclg.add((property, SH.maxCount, Literal(maxCount)))
        if int(value_rank) == -2 and datatype is None and array_dimensions is None:
            pass
        elif is_property:
            # In case the rank_subshapes_enabled is activated, we need to check if shape already exists
            # to avoid duplicate shapes
            shape_name = self.create_shacl_property_name(value_rank, array_dimensions, datatype, contentclass)
            shape_name_is_known = (shape_name, RDF.type, SH.NodeShape) in self.shaclg
            if not shape_name_is_known or not self.value_rank_subshapes_enabled:
                # Only create the shape if it is not already known or if subshapes are disabled
                shapes = self.get_ngsild_property_constraints(value_rank,
                                                              array_dimensions,
                                                              datatype,
                                                              pattern,
                                                              is_iri,
                                                              contentclass)
                tuples = self.shacl_or(shapes)
                if not self.value_rank_subshapes_enabled:
                    self.shacl_add_to_shape(property, tuples)
            if self.value_rank_subshapes_enabled:
                self.shaclg.add((property, SH['node'], shape_name))
                if not shape_name_is_known:
                    # if shape is not known, it must have been created above so, reference it
                    self.add_value_rank_shape(shape_name, tuples, value_rank, array_dimensions, datatype)
        else:
            shapes = self.get_ngsild_relationship_constraints(is_array,
                                                              placeholder_pattern,
                                                              is_subcomponent,
                                                              is_iri,
                                                              contentclass)
            tuples = self.shacl_or(shapes)
            self.shacl_add_to_shape(property, tuples)
            if is_array or placeholder_pattern is not None:
                # A name in angle brackets makes a placeholder whatever the modelling rule; a rule without
                # placeholder (Optional, Mandatory) keeps sh:maxCount 1 above.
                self.shaclg.add((property, self.basens['isPlaceHolder'], Literal(True)))
            if placeholder_pattern is not None:
                self.shaclg.add((property, self.basens['hasPlaceHolderPattern'], Literal(placeholder_pattern)))
            if is_subcomponent:
                self.shaclg.add((property, RDF.type, self.basens['SubComponentRelationship']))
            else:
                self.shaclg.add((property, RDF.type, self.basens['PeerRelationship']))
        return property

    def add_value_rank_shape(self, shape_name, tuples, value_rank, array_dimensions, datatype):
        """Add standalone value_rank shape to the SHACL graph

        This property shape can later be referenced from other shapes. This helps
        to simplify shapes which are too nested
        Args:
            property (URIRef): The property shape to add the standalone sh:node to
            tuples (list): A list of tuples representing the shape constraints
        """
        if isinstance(datatype, list):
            datatype = datatype[0]

        self.shaclg.add((shape_name, RDF.type, SH.NodeShape))
        self.shacl_add_to_shape(shape_name, tuples)
        datatype_name = ""
        try:
            _, datatype_name = split_uri(datatype)
        except Exception:
            pass
        array_dim_str = ""
        array_dim = utils.collection_to_list(array_dimensions, self.data_graph)
        if isinstance(array_dim, list):
            array_dim_str = f' and multiplied arraydimensions={reduce(operator.mul, array_dim)}'
        message = f"ValueRank constraint for valuerank={utils.rank_value_to_string(value_rank)}"\
                  f" ({value_rank})"
        if datatype_name:
            message += f" and datatype={datatype_name}{array_dim_str}"
        self.shaclg.add((shape_name, SH.message, Literal(message)))

    def get_ngsild_relationship_constraints(self, is_array, placeholder_pattern, is_subcomponent, is_iri, contentclass):
        """Create constraints for ngsi-ld Relationship

        Args:
            is_array (bool): If set it means that this is derived from a Generic Placeholder
            placeholder_pattern (str): When retrieved from a Generic Placholder, it provides the pattern
                                      e.g. <placeholder> maps to arbitrary names and placeholder_<id> only
                                      to browsenames which start with placeholder_
            is_subcomponent (bool): True if is it part of a hierarchical information model
        """
        shapes = []
        innerproperty = utils.new_bnode()
        self.shaclg.add((innerproperty, SH.path, self.ngsildns['hasObject']))
        if is_iri:
            self.shaclg.add((innerproperty, SH.nodeKind, SH.IRI))
            if contentclass is not None:
                self.shaclg.add((innerproperty, SH['class'], contentclass))
        self.shaclg.add((innerproperty, SH.minCount, Literal(1)))
        self.shaclg.add((innerproperty, SH.maxCount, Literal(1)))
        shape_node = utils.new_bnode()
        self.shaclg.add((shape_node, SH.property, innerproperty))
        shapes.append(shape_node)
        return shapes

    def get_ngsild_property_constraints(self, value_rank, array_dimensions, datatype, pattern, is_iri, contentclass):
        """Create constraints for ngsi-ld Property

        There are three kind of specified properties:
        - "Property": Default scalar property, e.g. "value": 1
        - "ListProperty": List of Properties, e.g. "listValue": [1, 2, 3]
        - "JsonProerty": JSON Property, e.g. "json": {"key": "value"}

        Args:
            value_rank (int): OPC UA defined Value Rank
            array_dimensions (list(int)): list of integers according to OPC UA arrayDimension attribute
            datatype (URIRef): XSD Datatype
            pattern (str): Patter for generic Placeholder
        """
        shapes_list = []
        json_datatype = []
        non_json_datatypes = []
        if datatype is not None:
            json_datatype = [x for x in datatype if x == RDF.JSON]
            non_json_datatypes = [x for x in datatype if x != RDF.JSON]
        # A structure (rdf:JSON) is a JsonProperty whatever its value rank: NGSI-LD carries an array of
        # structures as the JSON array in "json", not as a ListProperty of JSON items (no data could
        # satisfy sh:datatype rdf:JSON on list items).
        # A datatype which also admits non-structure values (an abstract DataType) keeps its scalar and list
        # shapes for those.
        is_json = len(json_datatype) > 0
        only_json = is_json and len(non_json_datatypes) == 0
        if (value_rank is None and not only_json) or \
                (value_rank is not None and int(value_rank) < 0 and len(non_json_datatypes) > 0):
            innerproperty = utils.new_bnode()
            # It is a scalar!
            self.shaclg.add((innerproperty, SH.path, self.ngsildns['hasValue']))
            if is_iri:
                self.shaclg.add((innerproperty, SH.nodeKind, SH.IRI))
                if contentclass is not None:
                    self.shaclg.add((innerproperty, SH['class'], contentclass))
            else:
                self.shaclg.add((innerproperty, SH.nodeKind, SH.Literal))
                shapes = self.create_datatype_shapes(non_json_datatypes)
                tuples = self.shacl_or(shapes)
                self.shacl_add_to_shape(innerproperty, tuples)
            self.shaclg.add((innerproperty, SH.minCount, Literal(1)))
            self.shaclg.add((innerproperty, SH.maxCount, Literal(1)))
            shape_node = utils.new_bnode()
            self.shaclg.add((shape_node, SH.property, innerproperty))
            shapes_list.append(shape_node)
        if value_rank is not None and int(value_rank) != -1 and not only_json:
            # It is a list!
            innerproperty = utils.new_bnode()
            self.shaclg.add((innerproperty, SH.path, self.ngsildns['hasValueList']))
            if is_iri:
                array_validation_shape = self.get_array_validation_shape_for_iri(contentclass, array_dimensions)
            else:
                array_validation_shape = self.get_array_validation_shape(datatype,
                                                                         pattern,
                                                                         value_rank,
                                                                         array_dimensions)
            tuples = self.shacl_or(array_validation_shape)
            self.shacl_add_to_shape(innerproperty, tuples)
            self.shaclg.add((innerproperty, SH.minCount, Literal(1)))
            self.shaclg.add((innerproperty, SH.maxCount, Literal(1)))
            shape_node = utils.new_bnode()
            self.shaclg.add((shape_node, SH.property, innerproperty))
            shapes_list.append(shape_node)
        if is_json:
            # Treat JSON separate due to NGSI-LD specification
            innerproperty = utils.new_bnode()
            self.shaclg.add((innerproperty, SH.path, self.ngsildns['hasJSON']))
            self.shaclg.add((innerproperty, SH.nodeKind, SH.Literal))
            shapes = self.create_datatype_shapes(json_datatype)
            tuples = self.shacl_or(shapes)
            self.shacl_add_to_shape(innerproperty, tuples)

            self.shaclg.add((innerproperty, SH.minCount, Literal(1)))
            self.shaclg.add((innerproperty, SH.maxCount, Literal(1)))
            shape_node = utils.new_bnode()
            self.shaclg.add((shape_node, SH.property, innerproperty))
            shapes_list.append(shape_node)
        return shapes_list

    def shacl_add_to_shape(self, property_shape, tuples):
        if tuples is not None:
            for tup in tuples:
                self.shaclg.add((property_shape, tup[0], tup[1]))

    def create_datatype_shapes(self, datatypes):
        if datatypes is None or len(datatypes) == 0:
            return []
        else:
            dt_items = []
            for dt in datatypes:
                dt_node = utils.new_bnode()
                self.shaclg.add((dt_node, SH.datatype, dt))
                dt_items.append(dt_node)
            return dt_items

    def create_iri_shape(self):
        dt_items = []
        dt_node = utils.new_bnode()
        self.shaclg.add((dt_node, SH.nodeKind, SH.IRI))
        dt_items.append(dt_node)
        return dt_items

    def shacl_or(self, shapes):
        """Creates shacl_or node if more than one shape is provided

           In case only one shape is provided, then the "inner" properties are returned
           In case of more shapes, it is wrapped in an SHACL OR expression
        Args:
            shapes (): shapes to or, e.g. (in turtle notation) ( [sh:datatype xsd:integer] [sh:datatype xsd:string])

        Returns:
            RDF Nodes as tuple: (predicate, object)
        """
        if len(shapes) == 1:
            result = []
            # Get all elements in blank node
            for s, p, o in self.shaclg.triples((shapes[0], None, None)):
                result.append((p, o))
                # remove subject, it is expected to be relinked by the caller
                self.shaclg.remove((s, p, o))
            return result
        or_node = utils.new_bnode()
        Collection(self.shaclg, or_node, shapes)
        return [(SH['or'], or_node)]

    def get_typename(self, url):
        result = urlparse(url)
        if result.fragment != '':
            return result.fragment
        else:
            basename = os.path.basename(result.path)
            return basename

    def bind(self, prefix, namespace):
        self.shaclg.bind(prefix, namespace)

    def serialize(self, destination):
        self.shaclg.serialize(destination)

    def get_graph(self):
        return self.shaclg

    def get_shacl_iri_and_contentclass(self, g, node, parentnode, shacl_rule):
        typenode, templatenode = utils.get_type_and_template(g, node, parentnode, self.basens, self.opcuans)
        data_type = utils.get_datatype(g, node, typenode, templatenode, self.basens)
        value_rank, array_dimensions = utils.get_rank_dimensions(g, node, typenode, templatenode, self.basens,
                                                                 self.opcuans)
        shacl_rule['value_rank'] = value_rank
        shacl_rule['array_dimensions'] = array_dimensions
        shacl_rule['orig_datatype'] = data_type
        shacl_type, shacl_pattern = JsonLd.map_datatype_to_jsonld(g, data_type, self.opcuans)
        shacl_rule['pattern'] = shacl_pattern
        if data_type is not None:
            base_data_type = next(g.objects(data_type, RDFS.subClassOf))  # Todo: This must become a sparql query
            # IsAbstract is an attribute of the DataType node which defines the class
            data_type_node = next(g.subjects(utils.UARDF['definesType'], data_type), None)
            is_abstract = utils.rdfStringToPythonBool(
                next(g.objects(data_type_node, utils.UARDF['isAbstract']), False)) \
                if data_type_node is not None else False
            shacl_rule['isAbstract'] = is_abstract
            shacl_rule['datatype'] = shacl_type
            shacl_rule['pattern'] = shacl_pattern

            if data_type == self.opcuans['NodeId']:
                shacl_rule['is_iri'] = True
                shacl_rule['contentclass'] = shacl_type[0]
                shacl_rule['datatype'] = data_type
            elif base_data_type == self.opcuans['Enumeration'] or data_type == self.opcuans['Enumeration']:
                shacl_rule['is_iri'] = True
                shacl_rule['contentclass'] = data_type
            else:
                shacl_rule['is_iri'] = False
                shacl_rule['contentclass'] = None
        else:
            shacl_rule['is_iri'] = False
            shacl_rule['contentclass'] = None
            shacl_rule['datatype'] = None
            shacl_rule['isAbstract'] = None

    def get_modelling_rule_and_path(self, name, target_class, attributeclass, prefix, shape=None, bridge=None,
                                    fixed_member=False):
        """Modelling rule and path of the member `name` in the shape of `target_class`, or in `shape`
        when given (a declaration shape, which has no target class). An inherited member is found in the
        shape of the superclass (supertype or interface) which declares it; the class's own shape is asked
        first, so that its declaration wins over the one it overrides.

        The members of all these shapes are matched together, so that a fixed-name member of a superclass
        takes precedence over a placeholder of the class, as it did when one shape held both. Of the
        declarations of one path, the nearest (the class's own, then its superclasses in order) is used.

        `fixed_member` says that a declaration of the child's parent declares a member with the child's fixed
        name (its semantic bridge). Such a child is no instance of a placeholder, also when that member gets
        no property, e.g. because its type has no rules.

        See _modelling_rule_and_path for how a member is matched."""
        try:
            if shape is not None:
                rows = self._member_rows(name, target_class, attributeclass, prefix, shape, bridge)
            else:
                rows, paths = [], set()
                for shape_class in self.shape_classes(target_class):
                    own = self._member_rows(name, shape_class, attributeclass, prefix, None, bridge)
                    rows += [row for row in own if row[0] not in paths]
                    paths.update(row[0] for row in own)
        except Exception:
            return True, True, None
        return self._modelling_rule_and_path(name, target_class, prefix, rows, attributeclass, fixed_member)

    def _modelling_rule_and_path(self, name, target_class, prefix, rows, attributeclass, fixed_member=False):
        """Modelling rule and path of the member `name` from the matching `rows` (see _member_rows).

        A BrowseName is a QualifiedName: its namespace is part of it. `bridge` is the member's own semantic
        bridge (the namespace of its BrowseName plus has<name>, see nodesetparser); when given, a member
        with a fixed name matches only the path of exactly that bridge, so a member of another namespace
        is not taken for the declaration of the same name. A placeholder (e.g. <Pump>) is matched by its
        pattern alone, since the BrowseNames of its instances may be in any namespace.

        Membership of a placeholder relationship is decided as for the placeholders a declaration adds,
        whether a type defines it or a declaration adds it: where the pattern has a fixed part (Item<no>),
        the whole browse name decides, whatever the child's class, so that the shape's sh:class reports a
        wrong type. Where the whole browse name is the placeholder (<Part>), every name matches, so only
        children of its class or a subclass count as instances. A fixed-name member of the type, or of the
        declaration, takes precedence over a placeholder, also when only `fixed_member` knows it."""
        optional = True
        array = True
        path = None
        warn_message = None
        try:
            results = self._placeholder_members(rows, attributeclass, fixed_member)
            if len(results) > 1:  # try similarity between options
                warn_message = "Warning: found ambigous path match. Most likely due to use of generic FolderType \
or placeholders or both. Will try to guess the right value, but this can go wrong."
                similarity = []
                for result in results:
                    similarity.append(SequenceMatcher(None, prefix + name, str(result[4])).ratio())
                target_index = similarity.index(max(similarity))
            if len(results) == 1:
                target_index = 0
            if len(results) > 0:
                if results[target_index][0] is not None:
                    path = results[target_index][0]
                if int(results[target_index][2]) > 0:
                    optional = False
                if int(results[target_index][3]) <= 1:
                    array = False
            if len(results) > 1:
                confidence = ''
                if similarity[target_index] == 1.0:
                    confidence = "with high confidence"
                if similarity[target_index] < 0.5:
                    confidence = "with low confidence"
                warn_message += f" Guessed to use {path} for {name} and class {target_class} {confidence}."
        except Exception:
            pass
        if warn_message is not None:
            print_warning('ambiguous path match', warn_message)
        return optional, array, path

    def _member_rows(self, name, target_class, attributeclass, prefix, shape=None, bridge=None):
        """The relationship members of the shapes of `target_class` (or of `shape`) which the member `name`
        may be, as rows (path, pattern, mincount, maxcount, localName, shclass), name matches first.

        A walk over the properties of these shapes only: a SPARQL query over the whole shapes graph costs
        as much per member as the graph is large, and the instance scan asks for every member of every
        entity, in the shape of its type and of each superclass.

        - Only relationships count: a property whose own sh:property has the path ngsi-ld:hasObject.
        - A name match: the path is the member's semantic bridge when given, otherwise its local name (after
          the last '/' or '#') is prefix + name. In the shape of a type, a fixed-name member matches only
          with the child's class as its sh:class; in a declaration shape the name alone decides.
        - A placeholder (base:hasPlaceHolderPattern) matches when the pattern matches the whole browse name,
          or by name as above.
        """
        if shape is not None:
            shapes = [shape] if (shape, RDF.type, SH.NodeShape) in self.shaclg else []
        elif target_class is None:
            return []
        else:
            shapes = [s for s in self.shaclg.subjects(SH.targetClass, URIRef(target_class))
                      if (s, RDF.type, SH.NodeShape) in self.shaclg]
        has_object = self.ngsildns['hasObject']
        prefixname = f'{prefix}{name}'
        rows = []
        for node_shape in shapes:
            for property in self.shaclg.objects(node_shape, SH.property):
                for path in self.shaclg.objects(property, SH.path):
                    local_name = re.sub(r'.*[#/](?=[^#/]*$)', '', str(path))
                    by_name = path == URIRef(bridge) if bridge is not None else local_name == prefixname
                    patterns = list(self.shaclg.objects(property, self.basens['hasPlaceHolderPattern'])) or [None]
                    maxcounts = list(self.shaclg.objects(property, SH.maxCount)) or [None]
                    mincounts = list(self.shaclg.objects(property, SH.minCount)) or [None]
                    for obj in self.shaclg.objects(property, SH.property):
                        if (obj, SH.path, has_object) not in self.shaclg:
                            continue
                        for shclass in list(self.shaclg.objects(obj, SH['class'])) or [None]:
                            for pattern in patterns:
                                if pattern is not None:
                                    compiled = self._placeholder_regex(pattern)
                                    matches = by_name or (compiled is not None and
                                                          compiled.search(str(name)) is not None)
                                elif shape is None:
                                    matches = by_name and shclass is not None and attributeclass is not None \
                                        and shclass == URIRef(attributeclass)
                                else:
                                    matches = by_name
                                if not matches:
                                    continue
                                for maxcount in maxcounts:
                                    for mincount in mincounts:
                                        rows.append(((0 if by_name else 1),
                                                     (path, pattern, mincount, maxcount, Literal(local_name),
                                                      shclass)))
        return [row for _, row in sorted(rows, key=lambda item: item[0])]

    def _placeholder_regex(self, pattern):
        """The compiled regex of a placeholder pattern, matching the whole browse name, or None (with a warning,
        once) when it is not a valid regex, so that one bad pattern loses only its own matches."""
        cache = self.__dict__.setdefault('_placeholder_regexes', {})
        if pattern not in cache:
            try:
                cache[pattern] = re.compile(f'^{pattern}$')
            except re.error as error:
                print_warning('invalid placeholder pattern', f"Placeholder pattern {pattern} is no valid regex: "
                              f"{error}. It matches no child.")
                cache[pattern] = None
        return cache[pattern]

    def _placeholder_members(self, results, attributeclass, fixed_member=False):
        """The matches of get_modelling_rule_and_path that the child of class `attributeclass` is a member of.

        A fixed-name match takes precedence over placeholders; a child that a declaration names as a fixed-name
        member (`fixed_member`) is no instance of a placeholder even without such a match. A fully generic
        placeholder (<Part>) takes in a child only when the child's class is the placeholder's class or a
        subclass of it. Of several placeholders that take in the child, the one of the most specific class is
        kept, e.g. Pumps' <Vibration> of VibrationMeasurementType rather than DI's <GroupIdentifier> of
        FunctionalGroupType."""
        fixed = [result for result in results if len(result) > 1 and result[1] is None]
        if fixed or fixed_member:
            return fixed
        _, generic_pattern = utils.normalize_angle_bracket_name('<x>')

        def shclass(result):
            return result[5] if len(result) > 5 else None

        members = []
        for result in results:
            if result[1] is not None and str(result[1]) == generic_pattern and shclass(result) is not None and \
                    attributeclass is not None and \
                    not utils.is_subclass(self.data_graph, attributeclass, shclass(result)):
                continue
            members.append(result)
        if len(members) > 1:
            specific = [result for result in members if shclass(result) is not None and
                        all(shclass(other) is None or
                            utils.is_subclass(self.data_graph, shclass(result), shclass(other))
                            for other in members)]
            if specific:
                members = specific
        return members

    def attribute_is_indomain(self, shapenode, attributename):
        """Check if attributename is already part of the shape

        Args:
            shapenode (URIRef): shape_node
            attributename (URIRef): attribute to check

        Returns:
            Bool: if attribute is found
        """
        properties = self.shaclg.objects(shapenode, SH.property)
        result = None
        for property in properties:
            path = next(self.shaclg.objects(property, SH.path), None)
            if str(path) == str(attributename):
                result = property
                break
        return result is not None

    def add_unit_code(self, property, code):
        """Require the UN/CEFACT common code `code` as the ngsi-ld:unitCode of the attribute that the property shape
        `property` constrains, in the form the SemForge SDK writes unit rules:
        [ sh:path ngsi-ld:unitCode ; sh:in ( "<code>" ) ; sh:minCount 1 ]."""
        unit = utils.new_bnode()
        self.shaclg.add((property, SH.property, unit))
        self.shaclg.add((unit, SH.path, self.ngsildns['unitCode']))
        self.shaclg.add((unit, SH.minCount, Literal(1)))
        codes = utils.new_bnode()
        Collection(self.shaclg, codes, [Literal(code)])
        self.shaclg.add((unit, SH['in'], codes))
        return unit

    def get_unit_code_of_property(self, property):
        """The ngsi-ld:unitCode the property shape `property` requires, or None."""
        if property is None:
            return None
        for unit in self.shaclg.objects(property, SH.property):
            if (unit, SH.path, self.ngsildns['unitCode']) not in self.shaclg:
                continue
            for codes in self.shaclg.objects(unit, SH['in']):
                for code in Collection(self.shaclg, codes):
                    return str(code)
        return None

    def get_unit_code(self, targetclass, propertypath, shape=None):
        """The unitCode required for the attribute `propertypath` by its nearest declaration with a unit: in `shape`
        when given (a declaration shape), else in the shape of `targetclass` and then of its superclasses."""
        if shape is not None:
            code = self.get_unit_code_of_property(self.get_property_from_shape(shape, propertypath))
            if code is not None:
                return code
        if targetclass is None:
            return None
        for shape_class in self.shape_classes(targetclass):
            code = self._declared_unit_code(shape_class, propertypath)
            if code is not None:
                return code
        return None

    def _declared_unit_code(self, targetclass, propertypath):
        """The unitCode the shape of `targetclass` itself requires for `propertypath`, or None."""
        shape = self.get_shape(targetclass)
        if shape is None:
            return None
        return self.get_unit_code_of_property(self.get_property_from_shape(shape, propertypath))

    def find_unit_conflicts(self):
        """The declarations which redeclare a variable with another unit than the nearest declaration of the same
        variable with a unit in the superclasses: a list of (class, path, own code, inherited code)."""
        conflicts = []
        for shape, targetclass in sorted(self.shaclg.subject_objects(SH.targetClass)):
            for property in sorted(self.shaclg.objects(shape, SH.property), key=str):
                code = self.get_unit_code_of_property(property)
                if code is None:
                    continue
                path = next(self.shaclg.objects(property, SH.path), None)
                for superclass in self.shape_classes(targetclass)[1:]:
                    inherited = self._declared_unit_code(superclass, path)
                    if inherited is not None:
                        if inherited != code:
                            conflicts.append((targetclass, path, code, inherited))
                        break
        return conflicts

    def get_targetclass(self, shapenode):
        return next(self.shaclg.objects(shapenode, SH.targetClass), None)

    def get_property_from_shape(self, shape, propertypath):
        """The property shape of `shape` with path `propertypath`, or None (also without a shape: None as subject
        would match the properties of every shape)."""
        result = None
        if shape is None:
            return None
        properties = self.shaclg.objects(shape, SH.property)
        for property in properties:
            path = next(self.shaclg.objects(property, SH.path))
            if str(path) == str(propertypath):
                result = property
                break
        return result

    def _get_property(self, targetclass, propertypath):
        """The property shape of `propertypath` in the shape of `targetclass`, or in the shape of the
        nearest superclass (supertype or interface) which declares it."""
        for shape_class in self.shape_classes(targetclass):
            try:
                # First find the right nodeshape
                shape = next(self.shaclg.subjects(SH.targetClass, shape_class))
            except StopIteration:
                continue
            for property in self.shaclg.objects(shape, SH.property):
                path = next(self.shaclg.objects(property, SH.path), None)
                if str(path) == str(propertypath):
                    return property
        return None

    def is_placeholder(self, targetclass, attributename, shape=None):
        """Whether the member `attributename` is a placeholder in the shape of `targetclass`, or in
        `shape` when given."""
        if shape is not None:
            property = self.get_property_from_shape(shape, attributename)
        else:
            property = self._get_property(targetclass, attributename)
        if property is None:
            return False
        try:
            return bool(next(self.shaclg.objects(property, self.basens['isPlaceHolder'])))
        except Exception:
            return False

    def type_has_rules(self, targetclass):
        """Whether the shape of `targetclass`, or of one of its superclasses (supertypes and interfaces), holds at
        least one property (rule)."""
        if targetclass is None:
            return False
        return any(True for shape_class in self.shape_classes(targetclass)
                   for shape in self.shaclg.subjects(SH.targetClass, shape_class)
                   for _ in self.shaclg.objects(shape, SH.property))

    def is_generic_placeholder(self, shape, propertypath):
        """Whether the placeholder `propertypath` in `shape` matches any name, i.e. its whole browse name is
        the placeholder (e.g. <Part>), so that a name cannot tell its instances apart from other children."""
        property = self.get_property_from_shape(shape, propertypath)
        if property is None:
            return False
        pattern = next(self.shaclg.objects(property, self.basens['hasPlaceHolderPattern']), None)
        if pattern is None:
            return False
        _, generic_pattern = utils.normalize_angle_bracket_name('<x>')
        return str(pattern) == generic_pattern

    def get_shclass(self, shape, propertypath):
        """sh:class required for the object of the relationship `propertypath` in `shape`, or None."""
        return self._get_shclass_from_property(self.get_property_from_shape(shape, propertypath))

    def _get_shclass_from_property(self, property):
        if property is None:
            return None
        result = None
        try:
            subproperty = next(self.shaclg.objects(property, SH.property))
            result = next(self.shaclg.objects(subproperty, SH['class']))
        except Exception:
            pass
        return result

    def update_shclass_in_property(self, property, shclass):
        try:
            subproperty = next(self.shaclg.objects(property, SH.property))
            self.shaclg.remove((subproperty, SH['class'], None))
            self.shaclg.add((subproperty, SH['class'], shclass))
        except Exception:
            pass


class Validation:
    """Stay compatible with Pyshacl - mid term replace it where possible
    """
    def __init__(self, shapes_graph, data_graph, extra_graph=None, strict=True, sparql_only=False,
                 no_sparql=False, debug=False):
        self.shapes_graph = shapes_graph
        self.data_graph = data_graph
        self.extra_graph = extra_graph
        self.strict = strict
        self.debug = debug
        self.sparql_only = sparql_only
        self.no_sparql = no_sparql
        self.sparql_graph = Graph()  # Will be replaced later by Oxigraph

    def update_results(self, message: str, conforms: bool, y: int) -> str:
        """
        This is a fix to keep complient with pyshacl.
        Update the number in the third line of a message by adding a given value y.

        Parameters:
            message (str): A multi-line string with at least three lines. The third line should
                contain a number in parentheses.
            y (int): The value to add to the extracted number.

        Returns:
            str: The updated message with the number in the third line increased by y.
        """
        lines = message.splitlines()
        if not conforms:
            lines[2] = re.sub(r'\((\d+)\)', lambda m: f'({int(m.group(1)) + y})', lines[2])
            return "\n".join(lines)
        elif y > 0:
            return f'Validation Report\nConforms: False\nResults ({y}):\n'
        else:
            return message

    def format_shacl_violation(self, results_graph):
        """
        Translates SHACL validation results into a human-readable SHACL message format.

        :param results_graph: An RDFLib Graph containing SHACL validation results.
        :return: A formatted string representation of the violations.
        """
        violations = []

        # Iterate over all validation result nodes
        for report_node in results_graph.subjects(RDF.type, SH.ValidationResult):
            severity = results_graph.value(report_node, SH.resultSeverity, None)
            source_shape = results_graph.value(report_node, SH.sourceShape, None)
            source_constraint_node = results_graph.value(report_node, SH.sourceConstraint, None)
            source_constraint_graph = utils.extract_subgraph(self.shapes_graph, source_constraint_node)
            source_constraint_dump = utils.dump_without_prefixes(source_constraint_graph)
            focus_node = results_graph.value(report_node, SH.focusNode, None)
            value_node = results_graph.value(report_node, SH.value, None)
            result_message = results_graph.value(report_node, SH.resultMessage, None)

            # Format the output
            violation_message = f"""\
    Constraint Violation in SPARQLConstraintComponent ({SH}SPARQLConstraintComponent):
        Severity: {severity}
        Source Shape: {source_shape}
        Focus Node: {focus_node}
        Value Node: {value_node}
        Source Constraint: {source_constraint_dump}
        Message: {result_message}
    """
            violations.append(violation_message)

        return "\n".join(violations)

    def add_term_to_query(self, query: str, target_class: URIRef) -> str:
        """
        Binds $this to the targets of sh:targetClass <target_class>, immediately after
        the first occurrence of the 'WHERE { ' clause in the given SPARQL query,
        accommodating variable whitespace.

        The binding follows rdfs:subClassOf*, because that is what SHACL means by
        sh:targetClass: "node is a target if node rdf:type/rdfs:subClassOf* C". An
        exact `$this a <target_class>` match instead silently produces no targets at
        all whenever the shape targets a class that is only ever instantiated through
        its subclasses -- nodeset2owl types nodes as opcua:VariableNodeClass,
        opcua:ObjectNodeClass and friends, never as opcua:BaseNodeClass directly, so
        every SPARQL constraint targeting opcua:BaseNodeClass used to be dead code.

        rdf:type and rdfs:subClassOf are written out in full so that the rewrite does
        not depend on which prefixes the constraint happens to declare.

        Args:
            query: A SPARQL query string.
            target_class: An rdflib.URIRef representing the target class.

        Returns:
            The modified SPARQL query string with the new term inserted.

        Raises:
            ValueError: If no valid 'WHERE' clause is found in the query.
        """
        # This regex matches "WHERE" followed by any whitespace, an opening curly brace,
        # and any additional whitespace. It is case-insensitive.
        pattern = re.compile(r'(WHERE\s*\{\s*)', flags=re.IGNORECASE)
        match = pattern.search(query)
        if not match:
            raise ValueError("The query does not contain a valid 'WHERE' clause.")

        rdf_type = "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"
        subclass_of = "<http://www.w3.org/2000/01/rdf-schema#subClassOf>"
        insertion = f"$this {rdf_type}/{subclass_of}* <{target_class}> . "
        insertion_point = match.end()
        new_query = query[:insertion_point] + insertion + query[insertion_point:]
        return new_query

    def fill_message_template(self, message_template: str, binding: dict) -> str:
        """
        Replaces placeholders of the form {?var} and {$var} in the message_template with the
        corresponding value from the binding dictionary.

        :param message_template: The SHACL message template containing placeholders.
        :param binding: A dictionary containing variable values.
        :return: The formatted message with placeholders replaced.
        """
        def replacer(match):
            var = match.group(2)  # Extract variable name (without ? or $)
            return str(binding.get(var, match.group(0)))  # Keep original placeholder if not found

        # Matches both {?var} and {$var}
        return re.sub(r'\{([\?$])([^}]+)\}', replacer, message_template)

    def validate_sparql_constraint(self, shape: URIRef, target_class: URIRef, sparql_constraint_node: BNode):
        """
        Validates all nodes of type target_class against a SPARQL constraint (a sh:sparql node).

        This function:
        - Extracts the sh:select query and sh:message from the constraint node.
        - Modifies the query by inserting "$this a <target_class> ." after the first WHERE clause.
        - Executes the modified query on the provided data_graph.
        - For each violation (i.e. each result row), fills in the message template using
            the query bindings.

        Returns:
            A tuple (conforms, results_graph, results_text) similar to pySHACL.
        """

        # Extract the sh:select query from the SPARQL constraint node.
        query_literal = self.shapes_graph.value(sparql_constraint_node, SH.select)
        if query_literal is None:
            raise ValueError("No sh:select query found on the SPARQL constraint node.")
        query = str(query_literal)

        # Extract the sh:message (if provided).
        message_literal = self.shapes_graph.value(sparql_constraint_node, SH.message)
        message_template = str(message_literal) if message_literal is not None else "SPARQL constraint violation."

        # Modify the query by inserting the condition using the helper function.
        modified_query = self.add_term_to_query(query, target_class)

        # Note: Here we assume that the query itself is written to bind $this as a variable.
        # We do not replace $this with a specific node URI because we intend the query to check
        # all nodes of type target_class in the graph.

        # Execute the modified query on the data graph.
        query_results = self.sparql_graph.query(modified_query)

        # Process query results: each row is a set of variable bindings.
        violations = []
        for row in query_results:
            # Build a dictionary mapping variable names to their bound values.
            bindings = {str(var): row[var] for var in row.labels}
            violations.append(bindings)

        # Construct the results text from the message template.
        if not violations:
            conforms = True
        else:
            conforms = False
            messages = []
            for bindings in violations:
                result_message = self.fill_message_template(message_template, bindings)
                bindings['resultMessage'] = result_message
                messages.append(result_message)

        # Build a minimal results graph.
        results_graph = Graph()

        for bindings in violations:
            report_node = utils.new_bnode()
            results_graph.add((report_node, SH.conforms, Literal(conforms)))
            results_graph.add((report_node, SH.resultMessage, Literal(bindings['resultMessage'])))
            results_graph.add((report_node, SH.focusNode, bindings['this']))
            results_graph.add((report_node, SH.value, bindings['this']))
            results_graph.add((report_node, SH.resultSeverity, SH.Violation))
            results_graph.add((report_node, SH.sourceShape, shape))
            results_graph.add((report_node, SH.sourceConstraint, sparql_constraint_node))
            results_graph.add((report_node, RDF.type, SH.ValidationResult))
        return conforms, results_graph

    def shacl_validation(self):
        """Execute a pyShacl validation but replace SPARQL queries
           because it is done suboptimal in pyShacl implementation

        Args:
            data_graph (_type_): _description_
            shapes_graph (_type_): _description_
            extra_graph (_type_): _description_
            strict (_type_): _description_
            debug (_type_): _description_

        Returns:
            _type_: _description_
        """
        full_results_graph = Graph()
        full_results_text = ''
        full_conforms = True
        # Remove al top level SPARQL queries which can be processed by
        # direct query
        # Precondition is a SH.targetClass and root level sh:sparql query
        if not self.strict:
            self.sparql_graph = Graph(store='Oxigraph')
            self.sparql_graph += self.data_graph + self.extra_graph
            for shape, _, _ in self.shapes_graph.triples((None, RDF.type, SH.NodeShape)):
                for s, p, o in self.shapes_graph.triples((shape, SH.sparql, None)):
                    list_of_target_classes = list(self.shapes_graph.objects(shape, SH.targetClass))
                    select_query = self.shapes_graph.value(o, SH.select)
                    for tc in list_of_target_classes:
                        if select_query is not None:
                            # Remove it from the Shapes Graph
                            if not self.no_sparql:
                                conforms, results_graph = self.validate_sparql_constraint(shape, tc, o)
                                full_results_graph += results_graph
                                full_results_text += self.format_shacl_violation(results_graph)
                                if not conforms:
                                    full_conforms = False
                            self.shapes_graph.remove((s, p, o))

        if not self.strict:
            data_graph = self.sparql_graph
            if self.sparql_only:
                data_graph = Graph()
            conforms, results_graph, results_text = validate(
                data_graph=data_graph,
                shacl_graph=self.shapes_graph,
                debug=self.debug
            )
            constraint_violations = len(list(full_results_graph.subjects(RDF.type, SH.ValidationResult)))
            full_results_graph += results_graph
            if not conforms:
                full_conforms = False
            results_text = self.update_results(results_text, conforms, constraint_violations)
            full_results_text = results_text + '\n' + full_results_text

        else:
            conforms, results_graph, results_text = validate(
                data_graph=self.data_graph,
                shacl_graph=self.shapes_graph,
                ont_graph=self.extra_graph,
                debug=self.debug
            )
            full_results_graph = results_graph
            full_conforms = conforms
            full_results_text = results_text
        return full_conforms, full_results_graph, full_results_text

    def find_shape_name(self, shape_node):
        """
        Traverse shape graph to find parent which is a Nodeshape and is a name
        Args:
            shape_node (node): Node which triggered the validation failure
        """
        parent_node = None
        paths = []
        inter_node = shape_node
        while parent_node is None and inter_node is not None:
            path = next(self.shapes_graph.objects(inter_node, SH.path, None), None)
            if path is not None and not isinstance(path, BNode):
                paths.append(path)
            inter_node = next(self.shapes_graph.subjects(SH.property, inter_node), None)
            if inter_node is not None and (inter_node, RDF.type, SH.NodeShape) in self.shapes_graph and \
                    isinstance(inter_node, URIRef):
                parent_node = inter_node
        return parent_node, paths

    def find_entity_id(self, focus_node):
        """
        Traverse data graph to find entity id and context

        Args:
            data_graph (Graph): RDF Graph
            focus_node (RDF Node): Data node which triggered the validation failure
        """
        parent_node = None
        inter_node = focus_node
        predicates = []
        if not isinstance(focus_node, BNode):
            # This is propbalby the entity node already
            # or useless to traverse since it starts with an IRI
            return focus_node, predicates
        while parent_node is None and inter_node is not None:
            s, p, _ = next(self.data_graph.triples((None, None, inter_node)), (None, None, None))
            if s is not None:
                inter_node = s
                type = self.data_graph.value(subject=s, predicate=RDF.type)
                if type is not None and not type.startswith(str(NGSILD)):
                    parent_node = s
                    inter_node = None
            else:
                parent_node = inter_node
            if p is not None:
                predicates.append(p)
        return parent_node, predicates
