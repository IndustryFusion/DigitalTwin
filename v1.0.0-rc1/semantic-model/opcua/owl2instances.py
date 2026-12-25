#!/usr/bin/env python3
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
import sys
import os
import urllib
import lib.jsonld as libjsonld
from lib.utils import warnings, print_warning
from collections import defaultdict
from rdflib import Graph, Namespace, URIRef, BNode
from rdflib.namespace import OWL, RDF, RDFS, SH
import argparse
import lib.utils as utils
from lib.utils import RdfUtils, OntologyLoader, UARDF
from lib.bindings import Bindings
from lib.jsonld import JsonLd
from lib.entity import Entity
from lib.shacl import Shacl
import lib.instance_coverage as coverage
import logging

logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper())
logger = logging.getLogger(__name__)


warnings.filterwarnings("ignore", message=".*anyType is not defined in namespace XSD.*")
attribute_prefix = utils.ATTRIBUTE_PREFIX
default_context_url = "https://industryfusion.github.io/contexts/staging/opcua/v0.2/context.jsonld"

query_namespaces = """
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?uri ?prefix ?ns WHERE {
    ?ns rdf:type base:Namespace .
    ?ns base:hasUri ?uri .
    ?ns base:hasPrefix ?prefix .
}
"""

query_subclasses = """
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>

CONSTRUCT {
  ?subclass rdfs:subClassOf ?superclass .
  ?subclass a owl:Class .
  ?superclass a owl:Class .
}
WHERE {
  ?subclass rdfs:subClassOf* <http://opcfoundation.org/UA/BaseObjectType> .
  ?subclass rdfs:subClassOf ?superclass .

  # Ensure both subclasses and superclasses are marked as owl:Class
  {
    ?subclass a owl:Class .
  } UNION {
    ?superclass a owl:Class .
  }
}
"""


randnamelength = 16
modelling_nodeid_optional = 80
modelling_nodeid_mandatory = 78
modelling_nodeid_optional_array = 11508
basic_types = [
    'String',
    'Boolean',
    'Byte',
    'SByte',
    'Int16',
    'UInt16',
    'Int32',
    'UInt32',
    'Uin64',
    'Int64',
    'Float',
    'DateTime',
    'Guid',
    'ByteString',
    'Double'
]
workaround_instances = [
    'http://opcfoundation.org/UA/DI/FunctionalGroupType',
    'http://opcfoundation.org/UA/FolderType'
]
datasetid_urn = 'urn:iff:datasetId'


def parse_args(args=sys.argv[1:]):
    parser = argparse.ArgumentParser(description='\
parse nodeset instance and create ngsi-ld model')

    parser.add_argument('instance', help='Path to the instance nodeset2 file.')
    parser.add_argument('-t', '--type',
                        help='Type of root object to be extracted, e.g. http://opcfoundation.org/UA/Pumps/',
                        required=False)
    parser.add_argument('-so', '--shacl-only', help='Only create SHACL shapes without JSON-LD instances.',
                        required=False, action='store_true')
    parser.add_argument('-ta', '--type-all', help='Extract all ObjectTypes of the mainontologies namespace.'
                        ' In additiion, extract all well known instances (i.e. referenced by the "objects" folder)',
                        required=False, action='store_true')
    parser.add_argument('-eid', '--extract-instance-declarations', help='Extract all instance declarations'
                        ' in order to validate them. This option only works with -ta option enabled.',
                        required=False, action='store_true')
    parser.add_argument('-j', '--jsonld',
                        help='Filename of jsonld output file',
                        required=False,
                        default='instances.jsonld')
    parser.add_argument('-e', '--entities',
                        help='Filename of entities output file',
                        required=False,
                        default='entities.ttl')
    parser.add_argument('-s', '--shacl',
                        help='Filename of SHACL output file',
                        required=False,
                        default='shacl.ttl')
    parser.add_argument('-b', '--bindings',
                        help='Filename of bindings output file',
                        required=False,
                        default='bindings.ttl')
    parser.add_argument('-c', '--context',
                        help='Filename of JSONLD context output file',
                        required=False,
                        default='context.jsonld')
    parser.add_argument('-d', '--debug',
                        help='Add additional debug info to structure (e.g. for better SHACL debug)',
                        required=False,
                        action='store_true')
    parser.add_argument('-ma', '--maximalshacl',
                        help='Add all types from nodes in the namespace.',
                        required=False,
                        action='store_true')
    parser.add_argument('-n', '--namespace', help='Namespace prefix for entities, SHACL and JSON-LD', required=True)
    parser.add_argument('-i', '--id',
                        help='ID prefix of the entities. The ID of every entity is "<prefix><base64url encoded '
                        'canonical ExpandedNodeId of its node>", default prefix: urn:uaentity:',
                        required=False)
    parser.add_argument('-xe', '--entity-namespace',
                        help='Overwrite Namespace for entities (which is otherwise derived from <namespace>/entity)',
                        required=False)
    parser.add_argument('-xc', '--context-url', help=f'Context URL, default: {default_context_url}',
                        default=f"{default_context_url}",
                        required=False)
    parser.add_argument('-r', '--recursive-import',
                        help='Import dependencies of dependencies',
                        required=False,
                        default=False,
                        action='store_true')
    parser.add_argument('-sw', '--suppress-warnings', type=str, nargs='*',
                        help='List of Warnings which are to be suppressed.')
    parser.add_argument('--no-properties', dest='properties', help='Do not follow OPC UA Properties (HasProperty). '
                        'By default they are followed: they become attributes of the entities, or sub-attributes of '
                        'the variable they belong to, e.g. EURange. The EngineeringUnits of a variable become '
                        'the unitCode of its attribute; this option leaves them out too.',
                        required=False, default=True, action='store_false')
    parser.add_argument('-p', '--properties', dest='properties_compat',
                        help='No effect, kept for compatibility: OPC UA Properties are followed by default.',
                        required=False, default=False, action='store_true')
    parser.add_argument('-vrs', '--value-rank-subshapes', help='Add ValueRank subshapes (instead of nest '
                        'the whole expression).',
                        required=False, default=False,
                        action='store_true')
    parser.add_argument('-sb', '--semantic-bridge', help='Add Semantic Bridge in JSON-LD to allow convenient '
                        'mapping back to OWL (includes --node-references)',
                        required=False, default=False,
                        action='store_true')
    parser.add_argument('-nr', '--node-references', help='Add a reference (base:hasNodeRef) from every entity to '
                        'the OPC UA node it is created from',
                        required=False, default=False,
                        action='store_true')

    parsed_args = parser.parse_args(args)
    return parsed_args


def get_ignored_hierarchical_references(follow_properties, opcua_namespace):
    """The hierarchical references the scan does not follow: HasProperty unless OPC UA Properties are followed
       (the default; --no-properties turns it off)."""
    if follow_properties:
        return []
    return [opcua_namespace['HasProperty']]


basens = None  # Will be defined by the imported ontologies
opcuans = None  # dito
ngsildns = Namespace('https://uri.etsi.org/ngsi-ld/')
scanned_types = set()
scanned_entities = set()
scanned_superclasses = set()     # supertypes and interfaces whose shapes are created
direct_types = set()             # types scanned as types of members or roots, not only as superclasses
# declaring type -> browse paths of declarations that add members more than one relationship deep
deep_additions = defaultdict(set)
# instance declaration node -> its declaration shape (one shape per declaration, also when several types
# refer to the same declaration node)
declaration_shapes = {}
empty_declarations = set()       # declarations whose additions give no rule
unit_codes = utils.UnitCodeReporter()  # reports units without a UN/CEFACT code (openspec gh-1276-opcua-unit-code)


def check_object_consistency(shapenode, attribute_path, classtype, suppress_warnings=False, add_entity=True):
    """Check if attribute_path is already known.
       In this case, it is important to differentiate between FolderTypes and
       regular objects. For FolderType, we are relaxed, and search for common
       superclass to make sure objects stay compliant.
       If it is a regular object, then this means that the reference has already
       been found. What can happen is that there is a superclass with the same
       attribute_path but different classtype. This is only allowed when
       classtype of superclass is subclass of existing. Since the objecttypes are
       always scanned from special to general, it the superclass classtype must
       always fit.

    Args:
        shapenode (URIRef): SHACL shape node to compare with (node on which the constraints are defined)
        attribute_path (URIRef): property path which is questioned
        classtype (URIRef): sh:class of referenced object through property

    Returns:
        bool, URIRef: stop_scanning, common superclass if found
    """
    needed_superclass = None
    property = shaclg.get_property_from_shape(shapenode, attribute_path)
    instancetype = shaclg.get_targetclass(shapenode)
    if property is None:
        if add_entity and instancetype is not None:
            e.add_instancetype(instancetype, attribute_path)
            e.add_type(classtype)
        return False, None
    # Check if opcua:FolderType or its subclasses. This needs special treatment
    is_folder = utils.is_subclass(g, instancetype, opcuans['FolderType']) if instancetype is not None else False
    shclass = shaclg._get_shclass_from_property(property)
    if is_folder:
        if shclass != classtype:
            common_superclass = utils.get_common_supertype(g, shclass, classtype)
            shaclg.update_shclass_in_property(property, common_superclass)
            if not suppress_warnings:
                warnmsg = f"Class inconsistency found in (FolderType) \
    {instancetype}. The class {shclass} and {classtype} are defined for the same reference {attribute_path}."
            print_warning('folder_reference_inconsistency', warnmsg)
        return True, needed_superclass
    else:  # Normal Object
        # shclass must be subclass of classtype since we assume that classtype must come
        # from a superclass
        is_subclass = utils.is_subclass(g, shclass, classtype)
        if not is_subclass and not suppress_warnings:
            warnmsg = f"Class inconsistency found in shape {shapenode}. \
The class {shclass} must be subclass of {classtype} found in the hierarchy."
            print_warning('subclass_inconsistency', warnmsg)
        return True, None


def check_variable_consistency(shapenode, attribute_path, classtype):
    if shaclg.attribute_is_indomain(shapenode, attribute_path):
        return True
    instancetype = shaclg.get_targetclass(shapenode)
    if instancetype is not None:
        e.add_instancetype(instancetype, attribute_path)
    e.add_type(classtype)
    return False


def uardf_import(graph):
    """The document the ontologies import as uardf ontology, by default the local uardf.ttl (as nodeset2owl.py)."""
    for imported in sorted(set(graph.objects(None, OWL.imports))):
        if str(imported).endswith('/uardf.ttl'):
            return imported
    return URIRef(utils.file_path_to_uri(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uardf.ttl')))


def collect_deep_additions(declaration, declaring_type, path, depth=0):
    """Record the object declarations below `declaration` which add members beyond their type. They are
    more than one relationship away from the owning type, so their additions are not validated."""
    if depth > 20:
        return
    for reference, child in rdfutils.get_all_subreferences(g, declaration, opcuans['HasChild']):
        if reference in ignored_hierarchical_references:
            continue
        nodeclass, childtype = rdfutils.get_type(g, child)
        if not rdfutils.isObjectNodeClass(nodeclass) or childtype is None:
            continue
        if next(g.objects(child, opcuans['HasModellingRule']), None) is None:
            continue
        childpath = f"{path}/{next(g.objects(child, UARDF['name']), child)}"
        if rdfutils.get_added_children(g, child, childtype, ignored_hierarchical_references):
            deep_additions[declaring_type].add(childpath)
        collect_deep_additions(child, declaring_type, childpath, depth + 1)


def report_deep_additions():
    """Report, once per declaring type, the declarations whose additions are not validated."""
    for declaring_type in sorted(deep_additions):
        paths = sorted(deep_additions[declaring_type])
        print_warning('deep_declaration_additions',
                      f"{declaring_type}: {len(paths)} instance declaration(s) add members more than one "
                      f"relationship deep, which are not validated: {', '.join(paths)}")


def scan_instance_types(rootentities):
    """Give every type of the instance nodes its shape, wherever the type occurs in the model.

    The type pass only reaches types through the type definitions of children, so a type which only occurs in an
    instance declaration or behind a non-hierarchical reference would get no shape. Types that add no
    member, or only Methods, to a supertype with a shape stay covered by that shape.
    """
    found = coverage.instance_object_types(g, rdfutils, rootentities, ignored_hierarchical_references,
                                           ignored_references)
    ordered = coverage.shape_order(g, rdfutils, found, ignored_hierarchical_references, ignored_references)
    scan_uncovered_instance_types(ordered, lasting_shaped_types())
    return ordered


def lasting_shaped_types():
    """The types whose node shapes outlast finalize_type_shapes: the types scanned as types (of members, roots or
    instance nodes), and superclasses whose shapes hold rules of their own. The shape of a superclass that only
    lies between other shapes is removed at the end, so it covers no type of the instances."""
    return {targetclass for targetclass in shaclg.get_graph().objects(None, SH.targetClass)
            if targetclass in direct_types or shaclg.type_has_own_rules(targetclass)}


def scan_uncovered_instance_types(ordered, shaped_types):
    """Scan the types of `ordered` (types of the instance nodes) that need a shape of their own; record for every
    other one its supertype chain, so that the entity pass finds the inherited members (placeholders, modelling
    rules, units) in the shapes of its supertypes, as for a scanned type. Returns whether a type was scanned."""
    scanned = False
    for objtype in ordered:
        if coverage.needs_own_shape(g, rdfutils, objtype, shaped_types, ignored_hierarchical_references,
                                    ignored_references):
            logger.debug(f"Scanning type of instance nodes: {objtype}")
            typenode = next(g.subjects(UARDF['definesType'], objtype))
            scan_type(typenode, objtype)
            scanned = True
            shaped_types = lasting_shaped_types()
        else:
            register_supertype_chain(objtype)
    return scanned


def register_supertype_chain(objtype):
    """Record the supertypes of a type without a shape of its own as the classes whose shapes hold its members,
    up to the first scanned type (as a type or as a superclass): its scan has recorded its superclasses."""
    chain = coverage.supertype_chain(g, objtype)
    for subtype, supertype in zip(chain, chain[1:]):
        if subtype in shaclg.superclasses or subtype in direct_types or subtype in scanned_superclasses:
            break
        shaclg.add_superclass(subtype, supertype)


def finalize_instance_type_shapes(ordered):
    """Finalize the type shapes; a type of the instances which counted on a shape that the finalisation removed
    is scanned then, and the shapes are finalized again."""
    finalize_type_shapes()
    for _ in range(len(ordered) + 1):
        if not scan_uncovered_instance_types(ordered, lasting_shaped_types()):
            return
        finalize_type_shapes()


def attribute_iri(key):
    """The IRI of an attribute key of the instances.

    Most keys are prefixed with the context's prefixes; the keys of Organizes and non-hierarchical references are
    prefixed with the instance ontology's (g.qname), which the context may name differently or not at all."""
    prefix = key.split(':', 1)[0]
    if ':' in key and prefix not in dict(context_graph.namespace_manager.namespaces()) and \
            prefix in dict(g.namespace_manager.namespaces()):
        return URIRef(g.namespace_manager.expand_curie(key))
    return URIRef(utils.expand_term(context_graph, key))


def is_reference_attribute(attribute):
    """True for attributes any object may carry: the node reference and OPC UA reference types (Organizes,
    non-hierarchical references), whose sub-property chain reaches References. Semantic bridge attributes are
    sub-properties of uardf:semanticBridgeReferenceType instead."""
    return attribute == basens['hasNodeRef'] or \
        opcuans['References'] in g.transitive_objects(attribute, RDFS.subPropertyOf)


def attribute_domain(attribute, instancetype):
    """The domain an attribute is declared with: reference attributes get BaseObjectType rather than every type that
    uses them, because several domains are an intersection in OWL."""
    return opcuans['BaseObjectType'] if is_reference_attribute(attribute) else instancetype


def declare_attributes(instance, instancetype):
    """Declare every attribute of the entity in the ontology for which no domain covers the entity's type."""
    supertypes = coverage.all_supertypes([g, e.get_graph()], instancetype)
    for key in instance:
        if key in coverage.ENTITY_KEYS:
            continue
        attribute = attribute_iri(key)
        if not coverage.has_covering_domain([g, e.get_graph()], attribute, supertypes):
            e.add_instancetype(attribute_domain(attribute, instancetype), attribute)


def report_uncovered_terms():
    """Warn once about the types and attributes of the instances which the shapes or the ontology do not cover."""
    uncovered = coverage.uncovered_terms(jsonld.instances, attribute_iri,
                                         shaclg.get_graph(), [g, e.get_graph()],
                                         exempt_attributes=[basens['hasNodeRef']],
                                         lacks_shape=lambda objtype, targets: coverage.lacks_shape(
                                             g, rdfutils, objtype, targets, ignored_hierarchical_references,
                                             ignored_references))
    if uncovered:
        lines = coverage.format_uncovered(uncovered, lambda iri: utils.get_prefixed(context_graph, iri))
        print_warning('uncovered_instance_terms', f"{len(lines)} type(s) of the instances are not fully covered by "
                      "the shapes and the ontology: " + ' | '.join(lines))


def scan_type(node, instancetype, shape_node=None, inherited=False):
    """Create the rules of `instancetype` from its type node `node`: in its own shape (sh:targetClass), or in
    `shape_node` when given (the nested shape of a variable, which holds the members of the variable's type).

    A type shape holds the declarations of the type itself. The declarations of its supertypes and of the
    interfaces it implements are in their own shapes, which apply to the instances of the type through
    rdfs:subClassOf (see scan_superclasses); a redeclaration which says nothing more than the declaration it
    overrides is dropped at the end (finalize_type_shapes).

    Returns:
        bool: whether the type has rules, its own or inherited ones
    """
    logger.debug('Scanning type: %s with node %s', instancetype, node)
    type_shape = shape_node is None
    hierarchy = rdfutils.get_all_supertypes_and_interfaces(g, instancetype, node, type_interfaces=not type_shape)
    if type_shape:
        shapename = shaclg.create_shacl_type(instancetype)
        if not inherited:
            direct_types.add(URIRef(instancetype))
        entries, supertype = split_own_declarations(hierarchy, instancetype)
        scan_superclasses(instancetype, entries, supertype)
    else:
        shapename = shape_node
        entries = hierarchy
    has_components = False
    for (curtype, curnode) in entries:
        children = rdfutils.get_all_subreferences(g, curnode, opcuans['HasChild'])
        for reference, target in children:
            if reference in ignored_hierarchical_references:
                continue
            if not type_shape and is_engineering_units(curnode, target):
                continue  # a variable's unit is its attribute's unitCode (add_unit_code_rule), no sub-attribute
            has_components = scan_type_recursive(target, curnode, instancetype, shapename,
                                                 reference) or has_components
        organizes = rdfutils.get_all_subreferences(g, curnode, opcuans['Organizes'])
        nonhierachical = rdfutils.get_all_subreferences(g, curnode, opcuans['NonHierarchicalReferences'])
        # Treat organizes like non-hierarchical references
        nonhierachical += organizes
        # Now group tuples after reference, i.e.
        # [(ref1, node1), (ref2, node2), (ref1, node2)] => [(ref1, [node1, node3]), (ref2, node2)]
        grouped = defaultdict(list)
        for key, value in nonhierachical:
            grouped[key].append(value)
        grouped_references = [(key, values) for key, values in grouped.items()]
        for generic_reference, target in grouped_references:
            if generic_reference not in ignored_references:
                has_components = scan_type_non_hierachical(target, curnode, instancetype, shapename,
                                                           generic_reference) or has_components
    if type_shape:
        has_components = shaclg.type_has_rules(instancetype) or has_components
    return has_components


def split_own_declarations(hierarchy, instancetype):
    """Split the inheritance hierarchy of `instancetype` (get_all_supertypes_and_interfaces) into the entries
    whose declarations are the type's own -- the type node, and an instance declaration with the interfaces it
    adds when the scan starts from one -- and the nearest supertype (type, typenode), or None."""
    for index, (curtype, _) in enumerate(hierarchy):
        if curtype is not None and curtype == URIRef(instancetype):
            rest = hierarchy[index + 1:]
            return hierarchy[:index + 1], (rest[0] if rest else None)
    return hierarchy, None


def scan_superclasses(instancetype, own, supertype):
    """Create the shapes of the interfaces `instancetype` implements and of its nearest supertype, each once,
    and record them -- interfaces first, then the supertype; what they inherit themselves is resolved when the
    hierarchy is asked for (Shacl.shape_classes) -- as the superclasses whose shapes
    hold the inherited members of `instancetype`, so that the scan of its instances finds them."""
    superclasses = []
    for curtype, curnode in own:
        if curtype is None or curnode is None:
            continue  # an instance declaration: the interfaces it adds are part of the scan
        superclasses += rdfutils.get_type_interfaces(g, curnode)
    if supertype is not None and supertype[1] is not None:
        superclasses.append(supertype)
    for superclass, supernode in superclasses:
        if superclass not in scanned_superclasses:
            scanned_superclasses.add(superclass)
            scan_type(supernode, superclass, inherited=True)
        shaclg.add_superclass(instancetype, superclass)  # what it inherits is resolved by shape_classes


def finalize_type_shapes():
    """After the scan of the types: compare every declaration a type shape holds with the declaration it
    overrides, the nearest one of the same path in the shapes of its superclasses.

    - A narrowed class must be a subclass of the overridden one (warning subclass_inconsistency otherwise).
    - A redeclaration which says the same as the overridden declaration is dropped, so that one rule is not
      checked (and reported) twice. A redeclaration which says more (e.g. mandatory instead of optional, or a
      subtype as class) stays: both apply, as the subtype's declaration narrows the supertype's.
    - Either way, the attribute's rdfs:domain is the superclass which declares it, not the overriding type.

    Finally the shapes of superclasses which hold no rule are removed: they are only part of the hierarchy.
    """
    for shape, targetclass in sorted(shaclg.shaclg.subject_objects(SH.targetClass)):
        superclasses = shaclg.shape_classes(targetclass)[1:]
        is_folder = None  # asked once per shape, and only when a declaration overrides another
        for property in sorted(shaclg.shaclg.objects(shape, SH.property), key=str):
            path = next(shaclg.shaclg.objects(property, SH.path), None)
            overridden = None
            for superclass in superclasses:
                supershape = shaclg.get_shape(superclass)
                if supershape is None:  # removed by an earlier finalisation: it holds no declaration
                    continue
                overridden = shaclg.get_property_from_shape(supershape, path)
                if overridden is not None:
                    break
            if overridden is None:
                continue
            shclass = shaclg._get_shclass_from_property(property)
            overridden_class = shaclg._get_shclass_from_property(overridden)
            if is_folder is None:
                is_folder = utils.is_subclass(g, targetclass, opcuans['FolderType'])
            if is_folder and shclass is not None and overridden_class is not None and shclass != overridden_class:
                # A folder organizes objects of either class: both declarations take their common supertype,
                # as one shape did when it held both (check_object_consistency).
                common = utils.get_common_supertype(g, shclass, overridden_class)
                shaclg.update_shclass_in_property(property, common)
                shaclg.update_shclass_in_property(overridden, common)
                print_warning('folder_reference_inconsistency', f"Class inconsistency found in (FolderType) "
                              f"{targetclass}. The class {shclass} and {overridden_class} are defined for the "
                              f"same reference {path}.")
            elif shclass is not None and overridden_class is not None and \
                    not utils.is_subclass(g, shclass, overridden_class):
                print_warning('subclass_inconsistency', f"Class inconsistency found in shape {shape}. The class "
                              f"{shclass} must be subclass of {overridden_class} found in the hierarchy.")
            # The attribute is declared by the superclass; an override narrows it but does not declare it again
            # (two rdfs:domain would mean an attribute of both classes at once)
            e.remove_instancetype(targetclass, path)
            if shaclg.same_property(property, overridden):
                shaclg.remove_property(shape, property)
    for shape, targetclass in list(shaclg.shaclg.subject_objects(SH.targetClass)):
        if targetclass not in direct_types and not shaclg.type_has_own_rules(targetclass):
            shaclg.remove_shape(shape)


def is_unconstrained_value(shacl_rule):
    """Whether a variable's rule gives no value shape: any value rank, no data type and no array
    dimensions (the case Shacl.create_shacl_property writes without one)."""
    value_rank = shacl_rule.get('value_rank')
    if value_rank is None or int(value_rank) != -2:
        return False
    return shacl_rule.get('datatype') is None and shacl_rule.get('array_dimensions') is None


def scan_type_recursive(o, node, instancetype, shapename, reftype):
    logger.debug(f"Scanning type recursively: {instancetype} with node {node} and reference {reftype} and shape"
                 f"{shapename}")
    shacl_rule = {}
    browse_name = next(g.objects(o, UARDF['name']))
    nodeclass, classtype = rdfutils.get_type(g, o)
    if rdfutils.isMethodNodeClass(nodeclass):
        return False
    attributename = rdfutils.get_semantic_bridge(g, node, o)
    rdfutils.get_modelling_rule(g, o, shacl_rule, instancetype)
    placeholder_pattern = None
    decoded_attributename = urllib.parse.unquote(attributename)
    if utils.contains_both_angle_brackets(decoded_attributename):
        _, placeholder_pattern = utils.normalize_angle_bracket_name(browse_name)
    shacl_rule['path'] = attributename

    if rdfutils.isObjectNodeClass(nodeclass):
        stop_scan, _ = check_object_consistency(shapename, attributename, classtype)
        if stop_scan:
            return True
        # check for loop
        if (instancetype, node, o) in scanned_types:
            pnodeclass, _ = rdfutils.get_type(g, node)
            if rdfutils.isObjectTypeNodeClass(pnodeclass):
                return False
            print(f"Warning: Found already scanned node {node}=>{o} in hierarchical references. Could be potentially \
a loop.")
            return False
        else:
            scanned_types.add((instancetype, node, o))
        has_components = False
        shacl_rule['is_property'] = False
        _, is_placeholder_array = rdfutils.get_modelling_rule(g, o, None, instancetype)
        if is_placeholder_array:
            # This indicates a placeholder
            shacl_rule['array'] = True
        if not is_placeholder_array and placeholder_pattern is not None:
            # The angle brackets make the member a placeholder; its modelling rule only limits the count of its
            # instances (Optional: at most one, Mandatory: exactly one).
            logger.info(f"Placeholder {o} has a modelling rule without placeholder: its count is limited by it.")
        if is_placeholder_array and placeholder_pattern is None:
            logger.warning(f"Array modelling rule found for node {o} but no placeholder pattern in Browsename"
                           f"{attributename}.")
        # Members this declaration adds beyond its type are part of the declaring type's definition.
        # They are validated one relationship deep, through a declaration shape (see below); deeper
        # additions are only reported.
        declaration = o
        additions = []
        declaring_type = None
        parent_nodeclass, _ = rdfutils.get_type(g, node)
        if rdfutils.isObjectTypeNodeClass(parent_nodeclass):
            declaring_type = next(g.objects(node, UARDF['definesType']), None)
            additions = rdfutils.get_added_children(g, declaration, classtype, ignored_hierarchical_references)
            if declaring_type is not None:
                collect_deep_additions(declaration, declaring_type, str(browse_name))
        # Now, get the type node. Do not recurse on the instance declaration
        # instance declarations might contain references which are not normative
        # for the type node
        _, typeiri = rdfutils.get_type(g, o)
        try:
            typenode = next(g.subjects(UARDF['definesType'], typeiri))
            o = typenode
        except Exception:
            pass
        components_found = scan_type(o, classtype)
        # scan_type reports the content of a type only on its first visit. A member of a declaration shape
        # (a shape without target) gets its rule whenever its type has rules, however often it was visited.
        if not components_found and shaclg.get_targetclass(shapename) is None and shaclg.type_has_rules(classtype):
            components_found = True
        if maximal_shacl:
            components_found = True
        # A placeholder, by its rule or by its name in angle brackets, is normative even if its type defines no
        # rules of its own: without the property, the parent shape would not allow these children at all.
        if is_placeholder_array or placeholder_pattern is not None or additions:
            components_found = True
        if components_found:
            has_components = True
            # only if modelling rule is defined (otherwise we assume that this is just
            # an instance declaration which contains references which are not normative
            shacl_rule['contentclass'] = classtype
            property = shaclg.create_shacl_property(shapename,
                                                    shacl_rule['path'],
                                                    shacl_rule['optional'],
                                                    shacl_rule['array'],
                                                    False,
                                                    True,
                                                    shacl_rule['contentclass'],
                                                    None,
                                                    is_subcomponent=True,
                                                    placeholder_pattern=placeholder_pattern,
                                                    reftype=reftype)
            if additions and declaring_type is not None and property is not None:
                declaration_shape = declaration_shapes.get(declaration)
                if declaration_shape is None:
                    declaration_shape = shaclg.get_declaration_shape_name(declaring_type, browse_name)
                    declaration_shapes[declaration] = declaration_shape
                    if shaclg.create_declaration_shape(declaration_shape):
                        for added_reference, added_child in additions:
                            scan_type_recursive(added_child, declaration, classtype, declaration_shape,
                                                added_reference)
                        if shaclg.remove_empty_declaration_shape(declaration_shape):
                            # none of the additions gives a rule: nothing to apply
                            empty_declarations.add(declaration)
                if declaration not in empty_declarations:
                    shaclg.add_node_to_relationship(property, declaration_shape)
    elif rdfutils.isVariableNodeClass(nodeclass):
        stop_scan = check_variable_consistency(shapename, attributename, classtype)
        if stop_scan:
            return True
        has_components = True
        try:
            # IsAbstract is an attribute of the type node which defines the class
            typenode = next(g.subjects(UARDF['definesType'], classtype))
            isAbstract = utils.rdfStringToPythonBool(next(g.objects(typenode, UARDF['isAbstract'])))
        except Exception:
            isAbstract = False
        if isAbstract:
            return False
        shacl_rule['is_property'] = True
        shaclg.get_shacl_iri_and_contentclass(g, o, node, shacl_rule)
        if placeholder_pattern is not None and is_unconstrained_value(shacl_rule):
            # A placeholder variable (e.g. DI's <ParameterIdentifier>) of any value rank and data type gives
            # no value shape, and its instances are named freely, so its name cannot be checked either: the
            # member would require an attribute literally called has<...>. It gives no rule.
            logger.info(f"Placeholder variable {o} has no value constraint: no rule.")
            return False
        shacl_node = shaclg.create_shacl_property(shapename,
                                                  shacl_rule['path'],
                                                  shacl_rule['optional'],
                                                  shacl_rule['array'],
                                                  True, shacl_rule['is_iri'],
                                                  shacl_rule['contentclass'],
                                                  shacl_rule['datatype'],
                                                  pattern=shacl_rule['pattern'],
                                                  value_rank=shacl_rule.get('value_rank'),
                                                  array_dimensions=shacl_rule.get('array_dimensions'),
                                                  reftype=reftype)
        if shacl_node is not None:
            if shacl_rule['datatype'] != opcuans['NodeId']:
                e.add_enum_class(g, shacl_rule['contentclass'])
            add_unit_code_rule(o, shacl_node, classtype)
            components_found = scan_type(o, classtype, shacl_node)
    return has_components


def is_engineering_units(variable, child):
    """Whether `child` is the EngineeringUnits Property of the variable (or variable type) `variable`."""
    return rdfutils.get_semantic_bridge(g, variable, child) == opcuans['hasEngineeringUnits']


def variable_type_unit(declaration, variabletype):
    """The unit of the nearest VariableType of `declaration` (its type or a supertype of it) whose
    EngineeringUnits have a value: scan_type leaves those out as a sub-attribute, so the declaration takes them."""
    try:
        hierarchy = rdfutils.get_all_supertypes_and_interfaces(g, variabletype, declaration, type_interfaces=False)
    except StopIteration:  # a type without a type node in the graph
        return None, None, None
    for _, node in hierarchy:
        if node is None or node == declaration:
            continue
        unit = utils.get_unit_code(g, node, opcuans, basens)
        if unit != (None, None, None):
            return unit
    return None, None, None


def add_unit_code_rule(declaration, property_shape, variabletype=None):
    """A declaration whose EngineeringUnits are a UN/CEFACT unit requires its common code as the attribute's
    unitCode; without EngineeringUnits of its own, the unit of its VariableType counts. Units are Properties:
    --no-properties leaves them out."""
    if not parse_properties:
        return
    code, kind, detail = utils.get_unit_code(g, declaration, opcuans, basens)
    if (code, kind, detail) == (None, None, None) and variabletype is not None:
        code, kind, detail = variable_type_unit(declaration, variabletype)
    if code is not None:
        shaclg.add_unit_code(property_shape, code)
    else:
        unit_codes.no_code(kind, declaration, detail)


def check_unit_redeclarations():
    """A subtype which redeclares a variable with another UN/CEFACT unit than its nearest supertype declaration
    makes every instance violate one of the two rules: stop the build."""
    conflicts = shaclg.find_unit_conflicts()
    for subtype, path, code, inherited in conflicts:
        print(f"Error: {subtype} redeclares the variable {path} with the unit {code}, but its supertype declares it "
              f"with the unit {inherited}. Every instance would violate one of the two unit rules.",
              file=sys.stderr)
    if conflicts:
        sys.exit(1)


def set_instance_unit_code(attribute, varnode, node_id, attributename, required):
    """Give the attribute made from the instance variable `varnode` its unitCode: the variable's own unit, or
    the unit `required` by its nearest declaration when it has none."""
    if not parse_properties:
        return
    code = unit_codes.instance_unit(utils.get_unit_code(g, varnode, opcuans, basens), required, node_id,
                                    attributename)
    if code is not None:
        attribute['unitCode'] = code


eu_range_key = None  # the prefixed name of opcua:hasEURange, set with the context
declared_eu_ranges = {}  # declaration node -> the JSON of its non-empty EURange, or None
type_declaration_nodes = {}  # type -> its type node and those of its supertypes and interfaces, nearest first


def is_empty_eu_range(value):
    """Whether the JSON of an EURange gives no bound: nothing at all, or a Range with neither Low nor High (an
    unknown bound, NaN or +-INF, is dropped when the nodeset is read)."""
    if not value:
        return True
    if isinstance(value, dict):
        body = value.get('xsd:Body')
        if isinstance(body, dict) and 'xsd:Range' in body:
            bounds = body['xsd:Range']
            return not isinstance(bounds, dict) or ('xsd:Low' not in bounds and 'xsd:High' not in bounds)
    return False


def eu_range_of(variable):
    """The JSON of the EURange Property of `variable` (an instance variable or a declaration) when it has a
    non-empty one, else None."""
    for _, child in rdfutils.get_all_subreferences(g, variable, opcuans['HasProperty']):
        if rdfutils.get_semantic_bridge(g, variable, child) != opcuans['hasEURange']:
            continue
        value = next(g.objects(child, basens['hasValue']), None)
        if value is None:
            return None
        value = jsonld.get_value(g, value, [RDF.JSON])
        return None if is_empty_eu_range(value) else value
    return None


def declared_eu_range_of(declaration):
    """eu_range_of a declaration, cached: declarations are shared by all instances of a type."""
    if declaration not in declared_eu_ranges:
        declared_eu_ranges[declaration] = eu_range_of(declaration)
    return declared_eu_ranges[declaration]


def type_declarations(classtype):
    """The nodes declaring the members of an instance of `classtype`: its type node, then those of its supertypes
    and interfaces, nearest first."""
    if classtype is None:
        return []
    classtype = URIRef(classtype)
    if classtype not in type_declaration_nodes:
        nodes = []
        typenode = next(g.subjects(UARDF['definesType'], classtype), None)
        if typenode is not None:
            try:
                hierarchy = rdfutils.get_all_supertypes_and_interfaces(g, classtype, typenode)
            except StopIteration:  # a supertype without a type node in the graph: the type's own node still counts
                hierarchy = [(classtype, typenode)]
            nodes = [node for _, node in hierarchy if node is not None]
        type_declaration_nodes[classtype] = nodes
    return type_declaration_nodes[classtype]


def member_declarations(declarations, parent, member, classtype):
    """The declarations of `member`, a child of `parent` whose declarations are `declarations` (nearest first):
    the children of these with the member's semantic bridge, e.g. the MotorTemperature which a type declares in
    its nested declaration of a FunctionalGroup, then the type node of the member's type `classtype` and those of
    its supertypes and interfaces. A nested declaration is nearer than the member's type."""
    bridge = rdfutils.get_semantic_bridge(g, parent, member)
    result = []
    if bridge is not None:
        for declaration in declarations or []:
            for child in g.objects(declaration, bridge):
                if child not in result:
                    result.append(child)
    for node in type_declarations(classtype):
        if node not in result:
            result.append(node)
    return result


def declares_fixed_member(declarations, bridge):
    """Whether one of `declarations` (the nodes declaring the children of a parent, see member_declarations)
    declares a member with the semantic bridge `bridge`, i.e. the same QualifiedName, that is no placeholder.
    A child with that name is this member and never an instance of a placeholder (#1348), also when the member
    gets no property in the shape because its type has no rules. A name in angle brackets (<Drive>) is a
    placeholder's, whatever the modelling rule of a declaration with that name, as in scan_type_recursive."""
    if bridge is None or utils.contains_both_angle_brackets(urllib.parse.unquote(str(bridge))):
        return False
    bridge = URIRef(bridge)
    for declaration in declarations or []:
        for child in g.objects(declaration, bridge):
            _, is_placeholder = rdfutils.get_modelling_rule(g, child, None, None)
            if not is_placeholder:
                return True
    return False


def declared_eu_range(declarations):
    """The non-empty EURange of the nearest of `declarations` that has one, or None: an empty declaration does
    not hide a range further away (openspec gh-1300-opcua-rulesets, decision 11)."""
    for declaration in declarations:
        value = declared_eu_range_of(declaration)
        if value is not None:
            return value
    return None


def set_instance_eu_range(attribute, varnode, parent, objtype, variable_declarations=None):
    """Give the attribute made from the instance variable `varnode` (a child of `parent`) its EURange: the
    variable's own non-empty one stays; without one, or with an empty one, the attribute carries the nearest
    declaration's non-empty EURange. `variable_declarations` are the declarations of `varnode` (nearest first,
    see member_declarations); without them, those found through the type `objtype` of `parent`."""
    if not parse_properties or eu_range_of(varnode) is not None:
        return
    if variable_declarations is None:
        _, classtype = rdfutils.get_type(g, varnode)
        variable_declarations = member_declarations(type_declarations(objtype), parent, varnode, classtype)
    value = declared_eu_range(variable_declarations)
    if value is not None:
        attribute[eu_range_key] = jsonld.get_ngsild_property(value, datatype=[RDF.JSON])


def scan_type_non_hierachical(target, node, instancetype, shapename, reftype):
    """scan non-hierarchical relationship

    Args:
        target (URIRef): targetnode
        node (URIRef): node containing the reference
        instancetype (URIRef): type for which the shacl constraint is defined
        shapename (URIRef): Name of SHACL Shape
        is_nh_reference (Bool): True for NH-references.
        reftype (URIRef): Reference name

    Returns:
        bool: True if the shape holds a rule for this reference afterwards
    """
    logger.debug(f"Scanning non-hierarchical reference: {reftype} with target {target} in node {node} for type"
                 f"{instancetype} and shape {shapename}")
    shacl_rule = {}
    # check if at least one object nodeclass is found
    full_attribute_name = reftype
    for t in target:
        nodeclass, _ = rdfutils.get_type(g, t)
        if not rdfutils.isVariableNodeClass(nodeclass):
            break

    if rdfutils.isObjectNodeClass(nodeclass) or rdfutils.isObjectTypeNodeClass(nodeclass):
        property = shaclg.get_property_from_shape(shapename, full_attribute_name)
        is_indomain = property is not None
        shclass = shaclg._get_shclass_from_property(property)
        for t in target:
            t_nodeclass, t_classtype = rdfutils.get_type(g, t)
            if rdfutils.isVariableNodeClass(t_nodeclass):
                warnmsg = f"Warning: Variable node {t} is target of \
non-owning or non-hierarchical reference {reftype} This will be ignored."
                if type_all is False:
                    print_warning('ignored_variable_reference', warnmsg)
                continue
            if shclass is None:
                shclass = t_classtype
            else:
                shclass = utils.get_common_supertype(g, shclass, t_classtype)
            check_object_consistency(shapename, full_attribute_name, shclass, not is_indomain, add_entity=False)
        if is_indomain:
            shaclg.update_shclass_in_property(full_attribute_name, shclass)
            return True
        shacl_rule['path'] = full_attribute_name
        rdfutils.get_modelling_rule(g, t, shacl_rule, instancetype)
        e.add_instancetype(attribute_domain(full_attribute_name, instancetype), full_attribute_name)
        e.add_type(shclass)
        maxcount = None

        shacl_rule['is_property'] = False
        shacl_rule['contentclass'] = shclass
        shaclg.create_shacl_property(shapename,
                                     shacl_rule['path'],
                                     True,
                                     False,
                                     False,
                                     True,
                                     shacl_rule['contentclass'],
                                     None,
                                     reftype=reftype,
                                     maxCount=maxcount)
        return True
    elif rdfutils.isVariableNodeClass(nodeclass) and type_all is False:
        warnmsg = f"Warning: Variable node {target} is target of \
non-owning or non-hierarchical reference {reftype} This will be ignored."
        print_warning('ignored_variable_reference', warnmsg)
    return False


def scan_entity(node, instancetype, id, optional=False, declaration_shape=None, declarations=None):
    """Scan the object `node` of the type `instancetype`. `declarations` are the nodes declaring its members,
    nearest first (see member_declarations); without them, those of its type."""
    logger.debug(f"Scanning entity: {node} for type {instancetype} with id {id}")
    node_id = rdfutils.generate_node_id(g, rootentity, node, id)
    # detect recursion
    if node_id in scanned_entities:
        return node_id

    instance = {}
    prefixed_type = utils.get_prefixed(context_graph, instancetype)
    instance['type'] = prefixed_type
    instance['id'] = node_id
    if node_references_enabled:
        noderef_key = utils.get_prefixed(context_graph, basens['hasNodeRef'])
        noderef_value = utils.get_prefixed(context_graph, node)
        instance[noderef_key] = jsonld.get_ngsild_vocab(noderef_value)
    instance['@context'] = [
        context_url
    ]
    followed_nodes.add(node)
    if declarations is None:
        declarations = type_declarations(instancetype)

    # Loop through all components
    has_components = False
    children = rdfutils.get_all_subreferences(g, node, opcuans['HasChild'])
    for reference, target in children:
        if reference not in ignored_hierarchical_references:
            has_components = scan_entity_recursive(node, id, instance, node_id, target, type=instancetype,
                                                   declaration_shape=declaration_shape,
                                                   declarations=declarations) or has_components
    organizes = rdfutils.get_all_subreferences(g, node, opcuans['Organizes'])
    for organizes_reference, target in organizes:
        has_components = scan_entity_nonrecursive(node, id, instance, node_id, target,
                                                  organizes_reference) or has_components
    non_hierarchicals = rdfutils.get_all_subreferences(g, node, opcuans['NonHierarchicalReferences'])
    for generic_reference, target in non_hierarchicals:
        if generic_reference not in ignored_references:
            has_components = scan_entity_nonrecursive(node, id, instance, node_id, target,
                                                      generic_reference) or has_components
    if has_components or not optional or maximal_shacl:
        declare_attributes(instance, URIRef(instancetype))
        jsonld.add_instance(instance)
        scanned_entities.add(node_id)
        return node_id
    else:
        return None


def scan_entity_variable(node, instancetype, id, optional=False, property_shape=None, declarations=None):
    """The attributes of the variables and Properties of the variable `node`; `declarations` are the nodes
    declaring them (see member_declarations)."""
    logger.debug(f"Scanning variable entity: {node} for type {instancetype} with id {id}")
    node_id = rdfutils.generate_node_id(g, rootentity, node, id)
    # detect recursion
    if node_id in scanned_entities:
        return node_id

    attributes = {}
    # Loop through all components
    has_components = False
    children = rdfutils.get_all_subreferences(g, node, opcuans['HasComponent'])
    for reference, target in children:
        has_components = scan_entity_recursive(node, id, attributes, node_id, target,
                                               parent_property=property_shape,
                                               declarations=declarations) or has_components
    children = rdfutils.get_all_subreferences(g, node, opcuans['HasProperty'])
    for reference, target in children:
        if reference in ignored_hierarchical_references or is_engineering_units(node, target):
            continue  # the unit is the attribute's unitCode (set_instance_unit_code), no sub-attribute
        has_components = scan_entity_recursive(node,
                                               id,
                                               attributes,
                                               node_id,
                                               target,
                                               is_property=True,
                                               declarations=declarations) or has_components
    non_hierarchicals = rdfutils.get_all_subreferences(g, node, opcuans['NonHierarchicalReferences'])
    for generic_reference, target in non_hierarchicals:
        if generic_reference not in ignored_references:
            has_components = scan_entity_nonrecursive(node, id, attributes, node_id, target,
                                                      generic_reference) or has_components
    return attributes


def scan_entity_recursive(node, id, instance, node_id, o, type=None, is_property=False, declaration_shape=None,
                          parent_property=None, declarations=None):
    """Scan the child `o` of `node`. `declaration_shape` constrains the members that the instance
    declaration of `node` adds beyond its type; they are looked up there when the type does not
    declare them. `parent_property` is the property shape of the variable `node` when `o` is one of its
    variables. `declarations` are the nodes declaring the children of `node`, nearest first (see
    member_declarations); without them, those of its type `type`."""
    logger.debug(f"Scanning entity recursively: {node} for type {type} with id {id}")
    has_components = False
    shacl_rule = {}
    if declarations is None:
        declarations = type_declarations(type)
    browse_name = next(g.objects(o, UARDF['name']))
    nodeclass, classtype = rdfutils.get_type(g, o)
    attributename = rdfutils.get_semantic_bridge(g, node, o)

    original_attributename = None
    fixed_member = declares_fixed_member(declarations, attributename)
    if type is not None:
        optional, array, path = shaclg.get_modelling_rule_and_path(browse_name, URIRef(type),
                                                                   classtype, attribute_prefix,
                                                                   bridge=attributename,
                                                                   fixed_member=fixed_member)
    else:
        optional, array, path = (None, None, None)
    if path is None and declaration_shape is not None and rdfutils.isObjectNodeClass(nodeclass):
        # An object member the declaration adds: found in the declaration shape by its semantic bridge (a fixed
        # name, namespace included) or its placeholder pattern, whatever its class, so that the shape's sh:class
        # checks the instance's class. A fully generic placeholder (e.g. <Part>) takes in only children of its
        # type or a subtype, as a placeholder that a type defines does (see get_modelling_rule_and_path).
        optional, array, path = shaclg.get_modelling_rule_and_path(browse_name, None, classtype,
                                                                   attribute_prefix, shape=declaration_shape,
                                                                   bridge=attributename,
                                                                   fixed_member=fixed_member)
    if path is not None:
        original_attributename = urllib.parse.quote(browse_name)
        attributename = path
    shacl_rule['optional'] = optional
    shacl_rule['array'] = array
    datasetId = None

    try:
        expanded_type = utils.expand_term(context_graph, instance['type'])
        is_placeholder = shaclg.is_placeholder(expanded_type, attributename) or \
            (declaration_shape is not None and
             shaclg.is_placeholder(None, attributename, shape=declaration_shape))
    except Exception:
        is_placeholder = False
    if is_placeholder:
        if original_attributename is None:
            print(f"Warning: Cannot find proper match in SHACL description for placeholder value \
{attributename}. Will keep it with default datasetId. But it is very likely that the SHACL validation \
will flag this.")
            datasetId = "@none"
        else:
            datasetId = rdfutils.get_semantic_bridge(g, node, o)

    if rdfutils.isObjectNodeClass(nodeclass):
        shacl_rule['is_property'] = False
        # A placeholder child is kept even without content, like its SHACL rule in scan_type_recursive
        child_declaration_shape = shaclg.get_declaration_shape(URIRef(type), attributename) \
            if type is not None else None
        relid = scan_entity(o, classtype, id, shacl_rule['optional'] and not is_placeholder,
                            declaration_shape=child_declaration_shape,
                            declarations=member_declarations(declarations, node, o, classtype))
        if relid is not None:
            has_components = True
            full_attribute_name = utils.get_prefixed(context_graph, attributename)
            if instance.get(full_attribute_name) is None:
                instance[full_attribute_name] = []
            attr_instance = jsonld.get_ngsild_relationship(relid)
            if is_placeholder and datasetId is not None:
                attr_instance['datasetId'] = datasetId
            if debug:
                attr_instance['debug'] = \
                    f'{full_attribute_name}, {str(node)}'
            instance[full_attribute_name].append(attr_instance)
            shacl_rule['contentclass'] = classtype
        if not shacl_rule['optional']:
            has_components = True
            shacl_rule['contentclass'] = classtype
    elif rdfutils.isVariableNodeClass(nodeclass):
        shacl_rule['is_property'] = True
        shaclg.get_shacl_iri_and_contentclass(g, o, node, shacl_rule)
        full_attribute_name = utils.get_prefixed(context_graph, attributename)
        try:
            value = next(g.objects(o, basens['hasValue']), None)
            if value is None:
                value = next(g.objects(o, basens['hasValueList']), None)
            if value is not None:
                if not shacl_rule['is_iri']:
                    value = jsonld.get_value(g, value, shacl_rule['datatype'])
                else:
                    # IRI but no Relationship
                    # Currently this means two types: ENUMS and NodeIds
                    # ENUMs need to be queried to translated to IRIs
                    # NodeIDs take directly the IRI from value
                    if shacl_rule['datatype'] == opcuans['NodeId']:
                        e.add_all_objects_of_type(g, value)
                    else:
                        e.add_contentclass_if_missing(g, shacl_rule['contentclass'])
                        value = e.get_contentclasses(g, shacl_rule['contentclass'], value)
                    if isinstance(value, BNode):
                        value = utils.collection_to_list(value, g, scalar_conversion=False)
            else:
                if not shacl_rule['is_iri']:
                    if shacl_rule['isAbstract']:
                        warnmsg = f"Abstract OPCUA DataType \
    {str(shacl_rule.get('orig_datatype'))} in instance attribute {attributename} \
    found without concreate value in {node}."
                        print_warning('abstract_datatype', warnmsg)
                    value = jsonld.get_default_value(shacl_rule['datatype'],
                                                     shacl_rule.get('orig_datatype'),
                                                     shacl_rule.get('value_rank'),
                                                     shacl_rule.get('array_dimensions'), g=g)
                else:
                    value = e.get_default_contentclasses(g,
                                                         shacl_rule['contentclass'],
                                                         shacl_rule.get('value_rank'),
                                                         shacl_rule.get('array_dimensions'))
        except Exception as error:
            logger.error(f"Error processing variable entity: {error}", exc_info=True)
        has_components = True
        if not shacl_rule['is_iri']:
            instance[f'{full_attribute_name}'] = \
                jsonld.get_ngsild_property(value, datatype=shacl_rule['datatype'])
        else:
            if value is None:
                value = jsonld.get_default_iri(shacl_rule['datatype'], shacl_rule.get('value_rank'),
                                               shacl_rule.get('array_dimensions'), g=g)
                if value != []:
                    # Only "valid" case is allowed empty list.
                    warnmsg = f"IRI value is not found for {full_attribute_name} in node {node}." \
                        f"Will use default '{value}' but this might trigger validation problems."
                    print_warning('no_iri_value', warnmsg)
            instance[f'{full_attribute_name}'] = jsonld.get_ngsild_property(value)
        if debug:
            instance[f'{full_attribute_name}']['debug'] = \
                f'{full_attribute_name}, {str(node)}'
        if not is_property:
            create_binding(node_id, o, attributename, shacl_rule)
        if parent_property is not None:
            declared = shaclg.get_property_from_shape(parent_property, attributename)
            required = shaclg.get_unit_code_of_property(declared)
        else:
            declared = shaclg._get_property(URIRef(type), attributename) if type is not None else None
            if declared is None and declaration_shape is not None:
                declared = shaclg.get_property_from_shape(declaration_shape, attributename)
            required = shaclg.get_unit_code(URIRef(type) if type is not None else None, attributename,
                                            shape=declaration_shape)
        variable_declarations = member_declarations(declarations, node, o, classtype)
        attributes = scan_entity_variable(o, classtype, id, shacl_rule['optional'], property_shape=declared,
                                          declarations=variable_declarations)
        utils.merge_attributes(instance[f'{full_attribute_name}'], attributes)
        set_instance_unit_code(instance[f'{full_attribute_name}'], o, node_id, full_attribute_name, required)
        set_instance_eu_range(instance[f'{full_attribute_name}'], o, node, type,
                              variable_declarations=variable_declarations)
    return has_components


def create_binding(node_id, var_node, attributename, shacl_rule):
    """Bind a Variable, so that the binding delivers the value in the same form as the instance has it."""
    logic = None
    attribute_type = None
    # value rank 0 is one or more dimensions: an array, as in the instance (get_default_contentclasses)
    is_scalar = shacl_rule.get('value_rank') is None or int(shacl_rule['value_rank']) < 0
    if not shacl_rule['is_iri'] and shacl_rule['datatype'] is not None and RDF.JSON in shacl_rule['datatype']:
        # A structure, or an array of structures, is a JsonProperty like in the instance
        attribute_type = utils.NGSILD['JsonProperty']
    elif is_scalar and shacl_rule['is_iri'] and shacl_rule['datatype'] != opcuans['NodeId']:
        e.add_contentclass_if_missing(g, shacl_rule['contentclass'])
        logic = bindingsg.enum_logic(shacl_rule['contentclass'])
    bindingsg.create_binding(g, URIRef(node_id), var_node, attributename, logic_transform=logic,
                             attribute_type=attribute_type)


def scan_entity_nonrecursive(node, id, instance, node_id, o, generic_reference=None):
    logger.debug(f"Scanning entity non-recursively: {node} for id {id} with generic reference {generic_reference}")
    has_components = False
    shacl_rule = {}
    nodeclass, classtype = rdfutils.get_type(g, o)
    attributename = rdfutils.get_semantic_bridge(g, node, o)
    prefixed_attribute_name = utils.get_prefixed(context_graph, attributename)
    shacl_rule['path'] = entity_namespace[attributename]

    if generic_reference is not None:
        prefixed_attribute_name = g.qname(generic_reference)
    if rdfutils.isObjectNodeClass(nodeclass):
        shacl_rule['is_property'] = False
        relid = rdfutils.generate_node_id(g, rootentity, o, id)
        if relid is not None:
            has_components = True
            if prefixed_attribute_name not in instance:
                instance[prefixed_attribute_name] = []
            toappend = jsonld.get_ngsild_relationship(relid)
            non_followed_nodes.add(o)
            if debug:
                toappend['debug'] = prefixed_attribute_name
            instance[prefixed_attribute_name].append(toappend)
            shacl_rule['contentclass'] = classtype
    elif rdfutils.isVariableNodeClass(nodeclass):
        if type_all is False:
            warnmsg = f"Warning: Variable node {o} is target of non-owning reference {prefixed_attribute_name}."\
                      " This will be ignored."
            print_warning('ignored_variable_reference', warnmsg)
    return has_components


if __name__ == '__main__':

    args = parse_args()
    instancename = args.instance
    rootinstancetype = args.type
    jsonldname = args.jsonld
    entitiesname = args.entities
    shaclname = args.shacl
    bindingsname = args.bindings
    contextname = args.context
    debug = args.debug
    namespace_prefix = args.namespace
    entity_id = args.id
    maximal_shacl = args.maximalshacl
    context_url = args.context_url
    entity_namespace = args.entity_namespace
    parse_properties = args.properties
    value_rank_subshapes_enabled = args.value_rank_subshapes
    semantic_bridge_enabled = args.semantic_bridge
    node_references_enabled = args.semantic_bridge or args.node_references
    shacl_only = args.shacl_only
    type_all = args.type_all
    extract_instance_declarations = args.extract_instance_declarations
    if entity_id is not None and not utils.has_iri_scheme(entity_id):
        print(f"Error: ID prefix '{entity_id}' does not start an IRI, the entity IDs would not be valid. Please use "
              "e.g. urn:mypump:sn1234: or leave it out to get the default urn:uaentity:.")
        sys.exit(1)
    if rootinstancetype is not None and type_all:
        print("Error: root-instance and type-all are mutually exclusive. Please either provide a root-instance or use"
              "type-all to extract all types.")
        sys.exit(1)

    if extract_instance_declarations and not type_all:
        print("Error: extract-instance-declarations only works in combination with type-all. Please use type-all to"
              " extract all types and then extract instance declarations.")
        sys.exit(1)
    # create the context_graph
    # Context graph is resolving the context_url and provides just the
    # namespace manager
    context_graph = libjsonld.get_context_namespaces(context_url)

    # set filter for warning suppressions
    for warnstr in args.suppress_warnings or []:
        message = f"{warnstr}.*"
        warnings.filterwarnings("ignore", message=message)
    entity_namespace = Namespace(f'{namespace_prefix}entity/') if entity_namespace is None else entity_namespace
    shacl_namespace = Namespace(f'{namespace_prefix}shacl/')
    binding_namespace = Namespace(f'{namespace_prefix}bindings/')
    g = Graph(store='Oxigraph')
    g.parse(instancename)
    # get all owl imports
    mainontology = next(g.subjects(RDF.type, OWL.Ontology))
    imports = g.objects(mainontology, OWL.imports)
    if args.recursive_import:
        ontology_loader = OntologyLoader(True)
        ontology_loader.init_imports(imports)
        g += ontology_loader.get_graph()
    else:
        for imprt in imports:
            h = Graph(store="Oxigraph")
            logger.info(f'Importing ontology {imprt}')
            h.parse(imprt)
            g += h
            for k, v in list(h.namespaces()):
                if k != '':
                    g.bind(k, v)

    types = []
    basens = next(Namespace(uri) for prefix, uri in list(g.namespaces()) if prefix == 'base')
    opcuans = next(Namespace(uri) for prefix, uri in list(g.namespaces()) if prefix == 'opcua')
    bindingsg = Bindings(namespace_prefix, basens)
    bindingsg.bind('base', basens)
    bindingsg.bind('binding', binding_namespace)
    shaclg = Shacl(g, namespace_prefix, basens, opcuans, value_rank_subshapes_enabled=value_rank_subshapes_enabled)
    shaclg.bind('shacl', shacl_namespace)
    shaclg.bind('ngsi-ld', ngsildns)
    shaclg.bind('sh', SH)
    shaclg.bind('base', basens)
    e = Entity(namespace_prefix, basens, opcuans)
    e.bind('base', basens)
    e.bind('example', utils.EX)
    e.bind('ngsi-ld', ngsildns)
    rdfutils = RdfUtils(basens, opcuans)
    e.create_ontolgoy_header(entity_namespace)
    # entities.ttl uses uardf terms (the node classes of NodeId targets), so it imports the uardf ontology:
    # the same document the input ontologies import, so a package built from entities.ttl carries it.
    e.add((URIRef(entity_namespace), OWL.imports, uardf_import(g)))
    for k, v in list(g.namespaces()):
        e.bind(k, v)
        shaclg.bind(k, v)

    jsonld = JsonLd(basens, opcuans)
    eu_range_key = utils.get_prefixed(context_graph, opcuans['hasEURange'])
    result = g.query(query_namespaces, initNs={'base': basens, 'opcua': opcuans})
    # The prefixes the namespaces declare (base:hasPrefix), for shacl.ttl as for entities.ttl: an import that
    # names a namespace with a generated ns<N> prefix would otherwise leave it in shacl.ttl (#1226).
    for uri, prefix, _ in result:
        e.bind(prefix, Namespace(uri))
        shaclg.bind(prefix, Namespace(uri))
    ignored_references = rdfutils.get_ignored_references(g)
    ignored_hierarchical_references = get_ignored_hierarchical_references(parse_properties, opcuans)

    # First scan the templates to create the rules
    # If there is a rootinstancetype defined, use it. Otherwise,
    # check if there is a machinery folder
    rootentity = None
    instancetypes = None
    if rootinstancetype is None and not type_all:
        machinery_nodes_and_types = rdfutils.get_machinery_nodes(g)
        if machinery_nodes_and_types is None:
            logger.error("Error: root-instance could not be determined. Neither type given explicitly (via -t) nor a \
Machinery Folder was found in instance ontology.")
            sys.exit(1)
        rootentity = machinery_nodes_and_types[0][0]
        rootinstancetype = machinery_nodes_and_types[0][1]
        if maximal_shacl:
            # Get all types which stem from objects in the entity namespace
            instancetypes = rdfutils.get_object_types_from_namespace(g, mainontology)
        else:
            instancetypes = [rootinstancetype]
    elif type_all:
        instancetypes = utils.get_all_types_in_namespace(g, opcuans["BaseObjectType"], mainontology, basens, opcuans)
    if rootinstancetype is not None:
        try:
            root = next(g.subjects(UARDF['definesType'], URIRef(rootinstancetype)))
        except Exception:
            print(f"Error: root-instance with type {rootinstancetype} not found. Please review the type parameter.")
            sys.exit(1)
        if instancetypes is None:
            instancetypes = [URIRef(rootinstancetype)]
    for instancetype in instancetypes:
        logger.debug(f"Scanning type: {instancetype}")
        root = next(g.subjects(UARDF['definesType'], URIRef(str(instancetype))))
        scan_type(root, instancetype)
    # The root entities are needed before the shapes are written: the types of the instance nodes get their shapes
    rootentities = None
    if extract_instance_declarations:
        rootentities = utils.get_all_objects_in_namespace(g, mainontology, basens, opcuans)
    elif type_all:
        rootentities = utils.get_all_objects_from_object_folder_in_namespace(g, mainontology, basens, opcuans)
    elif rootentity is None:
        # the instance node declares its type by uardf:hasTypeDefinition (rdf:type when the nodeset was
        # created with --enforce-opcua-type-semantic)
        rootentities = [next(g.subjects(UARDF['hasTypeDefinition'], URIRef(rootinstancetype)),
                             next(g.subjects(RDF.type, URIRef(rootinstancetype)), None))]
        if rootentities[0] is None and shacl_only:
            # Shapes of a type model without instances: nothing more to cover
            rootentities = []
        elif rootentities[0] is None:
            # the results of the type pass, as before the instance types were scanned
            check_unit_redeclarations()
            finalize_type_shapes()
            report_deep_additions()
            if shaclname is not None:
                shaclg.serialize(destination=shaclname)
            print(f"Error: no instance of type {rootinstancetype} found. Instances are usually dynamic nodes, "
                  "which are only exported when the nodeset was translated with nodeset2owl.py --serverUri.")
            sys.exit(1)
    else:
        rootentities = [rootentity]
    ordered_instance_types = scan_instance_types(rootentities)
    check_unit_redeclarations()
    finalize_instance_type_shapes(ordered_instance_types)
    check_unit_redeclarations()  # also for the types scanned after the finalisation
    report_deep_additions()
    if shaclname is not None:
        shaclg.serialize(destination=shaclname)
    if shacl_only:
        # If only SHACL shapes are to be created, skip the entity scanning
        sys.exit(0)
    # Then scan the entity with the real values
    entity_id = f'{entity_id}' if entity_id is not None else None
    non_followed_nodes = set()
    followed_nodes = set()
    for rootentity in rootentities:
        _, type = rdfutils.get_type(g, rootentity)
        scan_entity(rootentity, type, entity_id)
    # Check if nodes from non-hierarchical references are left-out
    for node_id in non_followed_nodes.difference(followed_nodes):
        _, type = rdfutils.get_type(g, node_id)
        scan_entity(node_id, type, entity_id)
    # Did we catch all? If not, give warning
    if len(non_followed_nodes.difference(followed_nodes)) > 0:
        warnstr = "Some nodes referenced by non-hierarchical references are not \
added. This will potentially create validation issues."
        print_warning('non_reached_nodes', warnstr)
    # Add types to entities
    for type in types:
        e.add_subclass(type)
    jsonld.serialize(jsonldname)
    # Add all subclassing to entities
    if entitiesname is not None:
        result = g.query(query_subclasses)
        e.add_subclasses(result)
        e.add_subclasses_recursive(g, UARDF['Node'])
        # A type is a subclass of every interface it implements, so that the shapes of the interfaces apply
        for typeclass, interfacetype in rdfutils.get_interface_subclasses(g):
            e.add_subclass_of(typeclass, interfacetype)
        e.serialize(destination=entitiesname)
    entities_ns = utils.extract_namespaces(e.get_graph())
    shacl_ns = utils.extract_namespaces(shaclg.get_graph())
    # The instances are compacted with the published context (--context-url), whose prefixes may differ from the
    # ones of the ontologies (e.g. DI as 'devices' there, 'di' here). The prefixes the instances use are written
    # into context.jsonld too, so the instances resolve through the generated context as through the published one.
    instances_ns = utils.used_prefixes(jsonld.instances, utils.extract_namespaces(context_graph))
    # One prefix per namespace: a generated ns<N> goes where a proper prefix names the namespace (#1226).
    final_namespaces = utils.merge_namespaces(entities_ns, shacl_ns, instances_ns)
    jsonld.dump_context(contextname, final_namespaces)
    if bindingsg.len() > 0:
        bindingsg.serialize(destination=bindingsname)
    report_uncovered_terms()
