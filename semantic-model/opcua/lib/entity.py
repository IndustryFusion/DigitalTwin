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
from rdflib import Graph, Namespace, Literal, URIRef, BNode
from rdflib.namespace import OWL, RDF, RDFS
from lib.utils import NGSILD, UARDF, collection_to_list, calculate_array_dimensions
import logging

logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper())
logger = logging.getLogger(__name__)

query_enumclass = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

CONSTRUCT { ?s ?p ?o .
            ?c ?classpred ?classobj .
            ?o2 base:hasEnumValue ?value .
            ?o2 base:hasValueClass ?class .
}
WHERE
 {
  ?s ?p ?o .
  ?s rdf:type ?c .
  ?c ?classpred ?classobj .
  ?s ?p2 ?o2 .
  ?o2 a base:ValueNode .
  ?o2 base:hasEnumValue ?value .
  ?o2 base:hasValueClass ?class .
}
"""

query_instance = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?instance WHERE {
    ?instance a ?c .
    ?instance base:hasValueNode ?valueNode .
    # A member may belong to several enumerations, with a value node for each: the value of the enumeration
    # asked for, not of another one.
    ?valueNode base:hasValueClass ?c .
    ?valueNode 	base:hasEnumValue ?value .
}
"""

query_default_instance = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?instance WHERE {
    ?instance a ?c .
    ?instance base:hasValueNode ?valueNode .
    # The lowest value of the enumeration asked for (a member may have other values in other enumerations),
    # the member's name breaking a tie, so that the default does not change from run to run.
    ?valueNode base:hasValueClass ?c .
    ?valueNode 	base:hasEnumValue ?value .
} order by ?value str(?instance) limit 1
"""


class Entity:
    def __init__(self, namespace_prefix, basens, opcuans):
        self.e = Graph()
        self.basens = basens
        self.opcuans = opcuans
        self.entity_namespace = Namespace(f'{namespace_prefix}entity/')
        self.e.bind('uaentity', self.entity_namespace)
        self.ngsildns = NGSILD
        self.e.bind('ngsi-ld', self.ngsildns)
        self.types = []

    def bind(self, prefix, namespace):
        self.e.bind(prefix, namespace)

    def add_type(self, type):
        self.types.append(type)

    def add_instancetype(self, instancetype, attributename):
        if not isinstance(attributename, URIRef):
            iri = self.entity_namespace[attributename]
        else:
            iri = attributename
        self.e.add((iri, RDF.type, OWL.ObjectProperty))
        self.e.add((iri, RDFS.domain, URIRef(instancetype)))
        self.e.add((iri, RDF.type, OWL.NamedIndividual))

    def remove_instancetype(self, instancetype, attributename):
        """Drop `instancetype` as rdfs:domain of `attributename` (its declaration there is the inherited one)."""
        self.e.remove((URIRef(attributename), RDFS.domain, URIRef(instancetype)))

    def add_subclass(self, type):
        self.e.add((type, RDF.type, OWL.Class))
        self.e.add((type, RDF.type, OWL.NamedIndividual))
        self.e.add((type, RDFS.subClassOf, self.opcuans['BaseObjectType']))

    def add_subclass_of(self, subclass, superclass):
        """subclass rdfs:subClassOf superclass, both as classes."""
        for cls in (subclass, superclass):
            self.e.add((cls, RDF.type, OWL.Class))
        self.e.add((subclass, RDFS.subClassOf, superclass))

    def add_subclasses_recursive(self, g, type):
        bindings = {'c': type}
        result = g.query("""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?subclass ?parent WHERE {
            ?subclass rdfs:subClassOf+ ?c .
            ?subclass rdfs:subClassOf ?parent .
        }""", initBindings=bindings,
                         initNs={'base': self.basens, 'opcua': self.opcuans})
        for row in result:
            self.e.add((row.subclass, RDF.type, OWL.Class))
            self.e.add((row.subclass, RDF.type, OWL.NamedIndividual))
            self.e.add((row.subclass, RDFS.subClassOf, row.parent))

    def add_all_objects_of_type(self, g, obj):
        if obj == RDF.nil:
            return
        if isinstance(obj, BNode):
            objects = collection_to_list(obj, g, scalar_conversion=False)
        else:
            objects = [obj]
        # Iterate over all objects in the list
        # collect all potential target nodes for NodeId references
        # after the loop, add them to the entity graph
        unique_onc = set()
        for o in objects:
            unique_onc.add(o)
            logger.info(f"Adding all potential target nodes for NodeId reference of type {o}")
            bindings = {'nodeclass': o}
            result = g.query("""
            PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
            SELECT ?onc ?type WHERE {
                ?nodeclass uardf:hasTypeDefinition ?type .
                ?onc uardf:hasTypeDefinition ?type .
                FILTER(?nodeclass != ?onc) .
            }""", initBindings=bindings, initNs={'base': self.basens, 'opcua': self.opcuans, 'uardf': UARDF})
            # Collect all unique rows in a set to avoid duplicates

            for row in result:
                unique_onc.add(row.onc)
            # Add all triples for each unique onc after collecting
        for onc in unique_onc:
            for (s, p, o) in g.triples((onc, None, None)):
                self.e.add((s, p, o))

    def add_subclasses(self, classes):
        self.e += classes

    def serialize(self, destination):
        self.e.serialize(destination)

    def add(self, triple):
        self.e.add(triple)

    def get_graph(self):
        return self.e

    def create_ontolgoy_header(self, entity_namespace, version=0.1, versionIRI=None):
        self.e.add((URIRef(entity_namespace), RDF.type, OWL.Ontology))
        if versionIRI is not None:
            self.e.add((URIRef(entity_namespace), OWL.versionIRI, versionIRI))
        self.e.add((URIRef(entity_namespace), OWL.versionInfo, Literal(0.1)))

    def add_enum_class(self, graph, contentclass):
        if contentclass is None or not isinstance(contentclass, URIRef):
            return
        bindings = {'c': contentclass}
        logger.info(f'Adding type {contentclass} to knowledge.')
        result = graph.query(query_enumclass, initBindings=bindings,
                             initNs={'base': self.basens, 'opcua': self.opcuans})
        self.e += result

    def get_contentclasses(self, g, contentclass, value):
        if value == RDF.nil:
            return value
        objects = value
        if isinstance(value, BNode):
            objects = collection_to_list(value, g, scalar_conversion=False)
        result = None
        if isinstance(objects, list):
            result = []
            for v in objects:
                foundclass = self.get_contentclass(contentclass, v)
                if foundclass is not None:
                    result.append(foundclass)
        else:
            result = self.get_contentclass(contentclass, value)
        return result

    def get_contentclass(self, contentclass, value):
        bindings = {'c': contentclass, 'value': value}
        result = self.e.query(query_instance, initBindings=bindings,
                              initNs={'base': self.basens, 'opcua': self.opcuans})
        foundclass = None
        if len(result) > 0:
            foundclass = list(result)[0].instance
        if foundclass is None:
            logger.warning(f'Warning: no instance found for class {contentclass} with value {value}')
        return foundclass

    def get_default_contentclasses(self, g, contentclass, rank, array_dimensions):
        """The default value of an enumeration variable without a value, as JsonLd.get_default_value gives it for
        other data types: a value rank >= 0 (one or more dimensions) is an array -- empty, unless the array
        dimensions give it a fixed length, then that many default instances -- and only a value rank < 0
        (scalar, any, scalar or one dimension) or none at all is the scalar default instance."""
        foundclass = self.get_default_contentclass(contentclass)
        if rank is None or int(rank) < 0:
            return foundclass
        array_length = calculate_array_dimensions(g, array_dimensions)
        if not array_length or foundclass is None:
            return []
        return [foundclass] * int(array_length)

    def get_default_contentclass(self, contentclass):
        bindings = {'c': contentclass}
        result = self.e.query(query_default_instance, initBindings=bindings,
                              initNs={'base': self.basens, 'opcua': self.opcuans})
        foundclass = None
        if len(result) > 0:
            foundclass = list(result)[0].instance
        return foundclass

    def add_contentclass_if_missing(self, g, contentclass):
        if g.value(contentclass, RDF.type) is not None and self.e.value(contentclass, RDF.type) is None:
            self.add_enum_class(g, contentclass)
