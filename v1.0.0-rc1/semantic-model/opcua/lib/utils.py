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

from urllib.parse import urlparse, quote, urlsplit, urlunsplit
from rdflib.namespace import RDFS, OWL, RDF
from rdflib import URIRef, Namespace, Graph, Literal, BNode
from rdflib.collection import Collection
from pathlib import Path
import re
import os
import json
import base64
from pyld import jsonld
import urllib
import warnings
import operator
from functools import reduce
import traceback

# Remote JSON-LD contexts: the NGSI-LD core context from the repository, never from uri.etsi.org (#1420).
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_CONTEXTS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), _os.pardir, _os.pardir, 'contexts')
if _CONTEXTS not in _sys.path:
    _sys.path.insert(0, _CONTEXTS)
try:
    import vendored_contexts  # noqa: E402
except ImportError:  # a copy outside the repository (SemForge imports lib.query_check): it installs its own
    vendored_contexts = None
if vendored_contexts is not None:
    vendored_contexts.install()

EX = Namespace("http://example.org/")
_V_SEG_REGEX = re.compile(r"/v(?P<maj>\d+)(?:\.\d+)?(?=/|$)")
ATTRIBUTE_PREFIX = 'has'
OPCUA_CORE_NAMESPACE = 'http://opcfoundation.org/UA/'
ENTITY_ID_PREFIX = 'urn:uaentity:'
UARDF = Namespace('http://opcfoundation.org/rdf/uacore#')
ROOT_PROPERTY_OF_SEMANTIC_BRIDGE = 'Aggregates'
WARNSTR = {
    'subclass_inconsistency': 'SUBCLASS_INCONSISTENCY',
    'folder_reference_inconsistency': 'FOLDER_INCONSISTENCY',
    'abstract_datatype': "ABSTRACT_DATATYPE",
    'no_default_instance': "NO_DEFAULT_INSTANCE",
    'no_iri_value': "NO_IRI_VALUE",
    'ignored_variable_reference': "IGNORED_VARIABLE_REFERENCE",
    'non_reached_nodes': "NON_REACHED_NODES",
    'ambiguous path match': "AMBIGUOUS_PATH_MATCH",
    'interface_not_subtype_of_interfacetype': "INTERFACE_NOT_SUBTYPE_OF_INTERFACETYPE",
    'deep_declaration_additions': "DEEP_DECLARATION_ADDITIONS",
    'no_unit_code': "NO_UNIT_CODE",
    'instance_unit_without_code': "INSTANCE_UNIT_WITHOUT_CODE",
    'uncovered_instance_terms': "UNCOVERED_INSTANCE_TERMS"
}

NULL_IRI = URIRef('urn:ngsi-ld:null')
DEFAULT_NODEID = URIRef('http://opcfoundation.org/UA/aT0x')  # core node i=1 (base64url of 'i=1')
DEFAULT_ENUMERATION_INSTANCE = URIRef('http://opcfoundation.org/UA/Unknown')
query_realtype = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>

SELECT ?nodeclass ?realtype WHERE {
  {
    VALUES ?nodeclass { uardf:Object uardf:Variable uardf:Method uardf:View
                        uardf:ObjectType uardf:VariableType uardf:DataType uardf:ReferenceType }
    ?node a ?nodeclass .
  }
    UNION
  {
    {
      ?node uardf:hasTypeDefinition ?realtype .
    }
    UNION
    {
      # graphs created with --enforce-opcua-type-semantic
      ?node a ?realtype .
      FILTER (!STRSTARTS(STR(?realtype), STR(uardf:)) && ?realtype != owl:NamedIndividual)
    }
    UNION
    {
      ?node uardf:definesType ?realtype .
      ?node a uardf:ObjectType .
    }
  }
}
"""


modelling_nodeid_optional = 80
modelling_nodeid_mandatory = 78
modelling_nodeid_optional_placeholder = 11508
modelling_nodeid_mandatory_placeholder = 11510
NGSILD = Namespace('https://uri.etsi.org/ngsi-ld/')
MACHINERY = Namespace('http://opcfoundation.org/UA/Machinery/')
ngsild_context = "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld"


def nodeId_to_iri(namespace, basens, nid, idtype, instance_id='', is_entityns=False):
    if instance_id is None:
        instance_id = ''
    quoted_node_id = urllib.parse.quote(nid, safe='')
    idt = idtype2String(idtype, basens)
    if instance_id != '' and is_entityns:
        instance_id = urllib.parse.quote(instance_id, safe='/:')
        if is_iri(instance_id):
            return URIRef(f'{instance_id}node{idt}{quoted_node_id}')
        else:
            return namespace[f'{instance_id}node{idt}{quoted_node_id}']
    return namespace[f'node{idt}{quoted_node_id}']


def has_iri_scheme(iri):
    return re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', str(iri)) is not None


def canonical_nodeid(idt, identifier):
    """Canonical OPC UA NodeId string without namespace part, e.g. 'i=31', 's=Foo'.

    idt is the identifier type character ('i', 's', 'g', 'b').
    """
    identifier = str(identifier)
    if idt == 'i':
        identifier = str(int(identifier))
    elif idt == 'g':
        identifier = identifier.strip('{}').lower()
    return f'{idt}={identifier}'


def expanded_nodeid_string(canonical_id, namespace_uri, server_uri=None):
    """Canonical ExpandedNodeId string, e.g. 'i=31', 'nsu=http://opcfoundation.org/UA/DI/;i=1001'
    or 'svu=urn:server;nsu=http://example.org/;i=5002'.

    Like in the OPC UA string representation, nsu is omitted for the core namespace (index 0).
    Static nodes are server independent and have no svu. Dynamic nodes only exist in a specific
    server, so its server URI (svu) becomes part of the id.
    """
    result = canonical_id
    if namespace_uri is not None and str(namespace_uri) != OPCUA_CORE_NAMESPACE:
        result = f'nsu={namespace_uri};{result}'
    if server_uri is not None:
        result = f'svu={server_uri};{result}'
    return result


def parse_expanded_nodeid(expanded_nodeid):
    """Inverse of expanded_nodeid_string: 'svu=<s>;nsu=<n>;i=5' -> (server_uri, namespace_uri, 'i', '5').

    server_uri/namespace_uri are None when not contained (namespace_uri None means the core namespace).
    """
    server_uri = namespace_uri = None
    rest = str(expanded_nodeid)
    if rest.startswith('svu='):
        server_uri, rest = rest[4:].split(';', 1)
    if rest.startswith('nsu='):
        namespace_uri, rest = rest[4:].split(';', 1)
    idt, identifier = rest.split('=', 1)
    return server_uri, namespace_uri, idt, identifier


def parse_qualified_name(qualified_name):
    """Inverse of canonical_qualified_name: 'nsu=<uri>;<name>' -> (uri, name), '<name>' -> (core, name)."""
    qualified_name = str(qualified_name)
    if qualified_name.startswith('nsu='):
        namespace_uri, name = qualified_name[4:].split(';', 1)
        return namespace_uri, name
    return OPCUA_CORE_NAMESPACE, qualified_name


def canonical_qualified_name(name, namespace_uri):
    """Canonical QualifiedName string, e.g. 'References' or 'nsu=http://opcfoundation.org/UA/DI/;DeviceType'."""
    if namespace_uri is None or str(namespace_uri) == OPCUA_CORE_NAMESPACE:
        return name
    return f'nsu={namespace_uri};{name}'


def base64url_nopad(value):
    return base64.urlsafe_b64encode(value.encode('utf-8')).decode('ascii').rstrip('=')


def expanded_nodeid_to_iri(namespace_prefix, expanded_nodeid):
    """IRI of a node: namespace URI as prefix plus base64url of the canonical ExpandedNodeId string.

    e.g. i=31 in http://opcfoundation.org/UA/ => http://opcfoundation.org/UA/aT0zMQ
    """
    return URIRef(f'{str(namespace_prefix)}{base64url_nopad(expanded_nodeid)}')


def parse_numeric_range(numeric_range):
    """Parse an OPC UA NumericRange string '<lo>:<hi>' or '<value>' into (lo, hi)."""
    numeric_range = numeric_range.strip()
    if ':' in numeric_range:
        lo, hi = numeric_range.split(':', 1)
        return int(lo), int(hi)
    return int(numeric_range), int(numeric_range)


def is_iri(iri):
    # Accepts only if the string starts with 'urn:', 'http://', or 'https://'
    iri_str = str(iri)
    return iri_str.startswith("urn:") or iri_str.startswith("http://") or iri_str.startswith("https://")


# The unit codes of OPC UA EngineeringUnits (openspec gh-1276-opcua-unit-code). OPC 10000-8 maps the UN/CEFACT
# common code into EUInformation.UnitId, one ASCII character per byte, most significant first.
UNECE_UNITS_NAMESPACE = 'http://www.opcfoundation.org/UA/units/un/cefact'
UNIT_OTHER_NAMESPACE = 'another namespace'
UNIT_NO_UNIT_ID = 'no unit id'
UNIT_INVALID_UNIT_ID = 'invalid unit id'
# UN/CEFACT Recommendation 20: a common code has two or three characters
UNIT_CODE_PATTERN = re.compile(r'[A-Z0-9]{2,3}')


def decode_unece_unit_id(unit_id):
    """Decode an EUInformation.UnitId into its UN/CEFACT common code (e.g. 4932940 = 0x4B454C = "KEL").

    Returns:
        (code, None) for a valid code; (None, UNIT_NO_UNIT_ID) for no unit id (none, or -1, which OPC UA defines
        as "no unit id available"); (None, UNIT_INVALID_UNIT_ID) for any other value: zero, other negatives, more
        than three bytes, or characters outside [A-Z0-9].
    """
    if unit_id is None:
        return None, UNIT_NO_UNIT_ID
    if isinstance(unit_id, bool):
        return None, UNIT_INVALID_UNIT_ID
    if isinstance(unit_id, str) and re.fullmatch(r'-?[0-9]+', unit_id.strip()):
        unit_id = int(unit_id)
    if not isinstance(unit_id, int):
        return None, UNIT_INVALID_UNIT_ID
    if unit_id == -1:
        return None, UNIT_NO_UNIT_ID
    if unit_id <= 0 or unit_id > 0xFFFFFF:
        return None, UNIT_INVALID_UNIT_ID
    code = ''.join(chr(byte) for byte in unit_id.to_bytes(3, 'big').lstrip(b'\x00'))
    if not UNIT_CODE_PATTERN.fullmatch(code):
        return None, UNIT_INVALID_UNIT_ID
    return code, None


def _strip_json_prefixes(value):
    """EUInformation as nodeset2owl writes it has keys like "xsd:Body"; drop the prefixes."""
    if isinstance(value, dict):
        return {key.split(':')[-1]: _strip_json_prefixes(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_strip_json_prefixes(val) for val in value]
    return value


def unit_code_from_euinformation(value):
    """The UN/CEFACT common code of an EUInformation: the structure, the ExtensionObject holding it, or its JSON.

    Returns:
        (code, None, None) for a UN/CEFACT unit with a valid UnitId, (None, kind, detail) for a unit without a code,
        where kind is UNIT_OTHER_NAMESPACE, UNIT_NO_UNIT_ID or UNIT_INVALID_UNIT_ID, and (None, None, None) when
        there is no value: no unit at all.
    """
    if value is None:
        return None, None, None
    if isinstance(value, (str, Literal)):
        try:
            value = json.loads(str(value))
        except ValueError:
            return None, UNIT_INVALID_UNIT_ID, 'the value is no EUInformation'
    value = _strip_json_prefixes(value)
    if not isinstance(value, dict):
        return None, UNIT_INVALID_UNIT_ID, 'the value is no EUInformation'
    euinformation = value
    if 'Body' in value:
        euinformation = value['Body']
        if isinstance(euinformation, dict):
            euinformation = euinformation.get('EUInformation', euinformation)
    elif 'EUInformation' in value:
        euinformation = value['EUInformation']
    if not isinstance(euinformation, dict):
        return None, UNIT_INVALID_UNIT_ID, 'the value is no EUInformation'
    if not euinformation:
        return None, None, None  # an empty structure, the default of a value: no unit
    namespace = euinformation.get('NamespaceUri')
    if namespace is None or str(namespace).rstrip('/') != UNECE_UNITS_NAMESPACE:
        return None, UNIT_OTHER_NAMESPACE, f'the unit namespace {namespace} is not UN/CEFACT'
    unit_id = euinformation.get('UnitId')
    code, kind = decode_unece_unit_id(unit_id)
    if code is None:
        return None, kind, f'the UnitId {unit_id} encodes no UN/CEFACT common code'
    return code, None, None


def get_unit_code(g, varnode, opcuans, basens):
    """The unit of the variable `varnode`: its EngineeringUnits Property, decoded as unit_code_from_euinformation
    does. (None, None, None) if the variable has no EngineeringUnits, or none with a value."""
    for eunode in g.objects(varnode, opcuans['hasEngineeringUnits']):
        value = next(g.objects(eunode, basens['hasValue']), None)
        if value is not None:
            return unit_code_from_euinformation(value)
    return None, None, None


class UnitCodeReporter:
    """Reports the units which give no unitCode: once per kind (another namespace, no unit id, invalid unit id),
    and every instance whose own unit has no code where its type requires one."""

    def __init__(self):
        self.reported = set()

    def no_code(self, kind, node, detail):
        """Warn once per kind that a unit gives no unitCode."""
        if kind is None or kind in self.reported:
            return
        self.reported.add(kind)
        print_warning('no_unit_code', f"The EngineeringUnits of {node} give no NGSI-LD unitCode ({kind}: {detail}). "
                      f"Further units without a code for this reason ({kind}) are not reported.")

    def instance_unit(self, own, required, instance, variable):
        """The unitCode of an instance's variable.

        Args:
            own: (code, kind, detail) of the variable's own EngineeringUnits (get_unit_code)
            required: the code the nearest declaration of the variable requires, or None
            instance: id of the instance (entity), for the warning
            variable: name of the variable (attribute), for the warning

        Returns:
            The own code if the variable has a unit of its own, else the required one. An own unit without a code
            gives None: it is never replaced by the type's, so validation reports it.
        """
        code, kind, detail = own
        if code is not None:
            return code
        if kind is None:
            return required
        if required is not None:
            print_warning('instance_unit_without_code', f"{instance}: the variable {variable} has a unit without a "
                          f"UN/CEFACT code ({kind}: {detail}), but its type requires the unit {required}. It gets "
                          "no unitCode, and validation reports it.")
        else:
            self.no_code(kind, variable, detail)
        return None


def print_warning(dictid, message):
    warnlabel = WARNSTR.get(dictid)
    if warnlabel is None:
        warnlabel = "GENERAL_WARNING"
    warnstr = f"{warnlabel}: {message}"
    warnings.warn(warnstr)


def calculate_array_dimensions(g, array_dimensions):
    array_length = None
    if array_dimensions is not None:
        array_length = 0
        ad = Collection(g, array_dimensions)
        if len(ad) > 0:
            array_length = reduce(operator.mul, (item.toPython() for item in ad), 1)
    return array_length


def normalize_namespaceuri(uri):
    struri = str(uri)
    if (not struri.endswith('/') and not struri.endswith('#')) and struri.startswith('http'):
        struri += '/'
    elif not struri.endswith(':') and struri.startswith('urn'):
        struri += ':'
    return URIRef(struri)


def dump_graph(g):
    for s, p, o in g:
        print(s, p, o)


def downcase_string(s):
    return s[0].lower() + s[1:]


def isNodeId(nodeId):
    return 'i=' in nodeId or 'g=' in nodeId or 's=' in nodeId


def collection_to_list(collection, datagraph: Graph, scalar_conversion=True):
    """Convert an RDF collection to a Python list."""
    if collection is None:
        return None
    ad = Collection(datagraph, collection)
    col_list = []
    if len(ad) > 0:
        if scalar_conversion:
            col_list = [item.toPython() for item in ad]
        else:
            col_list = [item for item in ad]
    return col_list


def expand_term(graph: Graph, value: str):
    """
    Return a URIRef:
    - If value is a CURIE and prefix is known -> expand.
    - If value is an absolute IRI -> return as-is.
    - Otherwise -> raise or handle as needed.
    """
    IRI_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")  # scheme:
    if IRI_PATTERN.match(value):
        prefix = value.split(":", 1)[0]
        if prefix in dict(graph.namespace_manager.namespaces()):
            # It's a CURIE, not an IRI → expand
            return graph.namespace_manager.expand_curie(value)
        return URIRef(value)  # absolute IRI → keep

    # Otherwise attempt CURIE expansion
    return graph.namespace_manager.expand_curie(value)


def create_node_ref(idtype, id, nsuri, basens):

    # use nsu= scheme to make namespace explicit
    # replace nsuri by nsid in the following
    nsid = f'nsu={nsuri};'
    if idtype == basens.numericID:
        result = f'{nsid}i={id}'
    elif idtype == basens.guidID:
        result = f'{nsid}g={id}'
    elif idtype == basens.stringID:
        result = f'{nsid}s={id}'
    elif idtype == basens.opaqueID:
        result = f'{nsid}b={id}'
    else:
        result = None
        warnings.warn(f"Unknown idtype {idtype} for id {id}")
    return result


def rdfStringToPythonBool(literal):
    return str(literal).strip().lower() == "true"


def rank_value_to_string(value):
    """Convert an OPC UA rank value to its string representation.
    ValueRank meanings:
    -3: ScalarOrOneDimension
    -2: Any
    -1: Scalar
     0: OneOrMoreDimensions
     1: OneDimension
     >1: nDimensions

    Args:
        value (int): str
    """
    rank = int(value)
    if rank == -3:
        return 'ScalarOrOneDimension'
    elif rank == -2:
        return 'Any'
    elif rank == -1:
        return 'Scalar'
    elif rank == 0:
        return 'OneOrMoreDimensions'
    elif rank == 1:
        return 'OneDimension'
    elif rank > 1:
        return f'{rank}Dimensions'
    else:
        return 'UnknownRank'


def convert_to_json_type(result, basic_json_type):
    if basic_json_type == 'string':
        return str(result)
    if basic_json_type == 'boolean':
        return bool(result)
    if basic_json_type == 'integer':
        return int(result)
    if basic_json_type == 'number':
        return float(result)


def idtype2String(idtype, basens):
    if idtype == basens['numericID']:
        idt = 'i'
    elif idtype == basens['stringID']:
        idt = 's'
    elif idtype == basens['guidID']:
        idt = 'g'
    elif idtype == basens['opaqueID']:
        idt = 'b'
    else:
        idt = 'x'
        print('Warning no idtype found.')
    return idt


def extract_namespaces(graph):
    return {
        str(prefix): {
            '@id': str(namespace),
            '@prefix': True
        } for prefix, namespace in graph.namespaces()}


def used_prefixes(data, namespaces):
    """The entries of namespaces whose prefix starts a compact name ('prefix:local') among the keys and string
    values of data, at any depth. Absolute IRIs ('http://...') are not compact names."""
    used = set()

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                visit(key)
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, str):
            prefix, sep, local = value.partition(':')
            if sep and prefix in namespaces and not local.startswith('//'):
                used.add(prefix)

    visit(data)
    return {prefix: namespaces[prefix] for prefix in sorted(used)}


# A prefix rdflib generates for a namespace without one (ns1, ns2, ...).
GENERATED_PREFIX = re.compile(r'ns[0-9]+')


def merge_namespaces(*namespace_maps):
    """The namespaces of several graphs as one context, {prefix: {'@id': iri, '@prefix': True}}, later maps winning
    for a proper prefix as in a dictionary merge (#1226):
    - a generated prefix (ns<N>) goes when a proper prefix names its namespace: one prefix per namespace (gh-1001);
      two proper prefixes of one namespace (di and devices) both stay;
    - a namespace under several generated prefixes keeps the lowest;
    - each graph numbers its generated prefixes from 1, so one may name two namespaces: the lower IRI keeps it, the
      others get the lowest unused numbers, in the order of their IRIs, whatever order the maps come in."""
    proper = {}
    generated = {}  # iri -> the numbers of its generated prefixes
    for namespaces in namespace_maps:
        for prefix, entry in namespaces.items():
            if GENERATED_PREFIX.fullmatch(prefix):
                generated.setdefault(entry['@id'], set()).add(int(prefix[2:]))
            else:
                proper[prefix] = entry
    named = {entry['@id'] for entry in proper.values()}
    claims = {}  # number -> the iris whose lowest generated prefix it is
    for iri in sorted(generated):
        if iri not in named:
            claims.setdefault(min(generated[iri]), []).append(iri)
    result = dict(proper)
    renamed = []
    for number in sorted(claims):
        first, *others = sorted(claims[number])
        result[f'ns{number}'] = {'@id': first, '@prefix': True}
        renamed.extend(others)
    number = 1
    for iri in sorted(renamed):
        while f'ns{number}' in result:
            number += 1
        result[f'ns{number}'] = {'@id': iri, '@prefix': True}
    return result


def get_datatype(graph, node, typenode, templatenode, basens):
    datatype = next(graph.objects(node, basens['hasDatatype']), None)
    if datatype is None:
        if templatenode is not None:
            datatype = next(graph.objects(templatenode, basens['hasDatatype']), None)
        if datatype is None and typenode is not None:
            datatype = next(graph.objects(typenode, basens['hasDatatype']), None)
    return datatype


def attributename_from_type(type):
    basename = None
    url = urlparse(type)
    if url.path is not None:
        basename = os.path.basename(url.path)
        basename = basename.removesuffix('Type')
    return basename


def normalize_angle_bracket_name(s):
    # Check if there are any angle brackets in the input string
    if '<' in s and '>' in s:
        # Remove everything inside and including the angle brackets
        no_brackets = re.sub(r'<[^>]*>', '', s)

        # If the result is empty, it means the entire name was in brackets like <Tank>
        if no_brackets.strip() == '':
            # Extract the name inside the angle brackets
            base_name = re.sub(r'[<>]', '', s)
            # The pattern should match valid BrowseNames
            pattern = r'[a-zA-Z0-9_-]+'
        else:
            # Otherwise, use the part before the angle brackets
            base_name = no_brackets.strip()
            # Construct a pattern to match the base name followed by valid BrowseName characters
            pattern = re.sub(r'<[^>]*>', r'[a-zA-Z0-9_-]+', s)
    else:
        # If there are no angle brackets, the base name is just the input string itself
        base_name = s
        # Pattern matches exactly the base name
        pattern = re.escape(s)  # Escape any special characters in the base name

    # Return the cleaned base name and the regular expression pattern
    return base_name.strip(), pattern


def contains_both_angle_brackets(s):
    return '<' in s and '>' in s


def get_typename(url):
    result = urlparse(url)
    if result.fragment != '':
        return result.fragment
    else:
        basename = os.path.basename(result.path)
        return basename


def is_subclass(graph, class1, class2):
    """Check if class1 is subclass of class2
        Returns True when class1 is subclass of class2
    Args:
        graph (RDFLIB.Graph): Graph to search on
        class1 (URIRef): subclass to check
        class2 (URIRef): superclass to check
    """
    query = """
        PREFIX base: <https://industryfusion.github.io/contexts/ontology/v0/base/>
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

        ASK {{
            <{class1}> rdfs:subClassOf* <{class2}>
        }}
    """.format(class1=class1, class2=class2)
    result = graph.query(query)
    return list(result)[0]


def get_common_supertype(graph, class1, class2):
    superclass = None

    # Prepare the query by injecting the class1 and class2 URIs into the query string
    query_common_superclass = """
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT ?commonSuperclass (MIN(?depth1 + ?depth2) AS ?minDepth)
    WHERE {{

      # Find all superclasses of the first class (?class1)
      {{
        SELECT ?superclass1 (COUNT(?mid1) AS ?depth1)
        WHERE {{
            BIND(<{class1}> AS ?class1)
          ?class1 rdfs:subClassOf* ?mid1 .
          ?mid1 rdfs:subClassOf* ?superclass1 .
        }}
        GROUP BY ?superclass1
      }}

      # Find all superclasses of the second class (?class2)
      {{
        SELECT ?superclass2 (COUNT(?mid2) AS ?depth2)
        WHERE {{
          BIND(<{class2}> AS ?class2)
          ?class2 rdfs:subClassOf* ?mid2 .
          ?mid2 rdfs:subClassOf* ?superclass2 .
        }}
        GROUP BY ?superclass2
      }}

      # Find the common superclasses
      FILTER(?superclass1 = ?superclass2)
      BIND(?superclass1 AS ?commonSuperclass)
    }}
    GROUP BY ?commonSuperclass
    ORDER BY ?minDepth
    LIMIT 1
    """.format(class1=class1, class2=class2)  # Inject the URIs into the query

    try:
        result = graph.query(query_common_superclass)
        superclass = list(result)[0]['commonSuperclass']
    except Exception as e:
        print(f"Error: {e}")
        traceback.print_exc()
        pass
    return superclass


def file_path_to_uri(file_path):
    if str(file_path).startswith('http'):
        return URIRef(str(file_path))
    path = Path(os.path.abspath(str(file_path)))
    return URIRef(path.as_uri())


_bnode_serial = iter(range(10 ** 12))

# The label prefix of the generated blank nodes: specific, so a parsed blank
# node (JSON-LD keeps labels such as _:n0) never shares a label with them when
# both end up in one graph.
BNODE_PREFIX = 'opcuabnode'


def new_bnode():
    """A blank node labelled by creation order, not by a random id: the same
    input gives the same labels, so the serialization order is stable."""
    return BNode(f'{BNODE_PREFIX}{next(_bnode_serial)}')


def create_list(g, arr, datatype):
    if len(arr) == 0:
        return RDF.nil
    if datatype is None:
        literal_list = arr
    else:
        literal_list = [Literal(datatype(item)) for item in arr]
    nodes = [new_bnode() for _ in literal_list]
    for node, item, rest in zip(nodes, literal_list, nodes[1:] + [RDF.nil]):
        g.add((node, RDF.first, item))
        g.add((node, RDF.rest, rest))
    return nodes[0]


def get_all_types_in_namespace(g, opcua_type, namespace, basens, opcuans):
    """Derives all opcua types in a namespace

    Args:
        g (RDF Graph): graph to search in
        opcua_type (RDFURIRef): opcua type to derive (e.g. opcua:ObjectType)
        namespace (RDFURIRef): namespace to search in
    """
    query = """
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT ?subclass WHERE {{
        BIND(<{opcuatype}> as ?opcuatype)
        BIND(<{namespace}> as ?namespace)
        ?subclass rdfs:subClassOf+ ?opcuatype .
        FILTER(
            STRSTARTS(STR(?subclass), STR(?namespace)) &&
                !REGEX(
                SUBSTR(STR(?subclass), STRLEN(STR(?namespace)) + 1),
                  "[/#]"
            )
        )
    }}
    """.format(opcuatype=opcua_type, namespace=namespace)
    result = g.query(query, initNs={'base': basens, 'opcua': opcuans})
    # Transform result in list of URIRefs
    return [URIRef(str(r['subclass'])) for r in result]


def get_all_objects_from_object_folder_in_namespace(g, namespace, basens, opcuans):
    """Derives all opcua objects in a namespace

    Args:
        g (RDF Graph): graph to search in
        namespace (RDFURIRef): namespace to search in
    """
    query = """
    SELECT ?object WHERE {{
        BIND(<{namespace}> as ?namespace)
        ?objects uardf:nodeId "i=85" ;  # Objects folder
                 opcua:Organizes ?object .
        FILTER(
            STRSTARTS(STR(?object), STR(?namespace)) &&
                !REGEX(
                SUBSTR(STR(?object), STRLEN(STR(?namespace)) + 1),
                  "[/#]"
            )
        )
    }}
    """.format(namespace=namespace)
    result = g.query(query, initNs={'base': basens, 'opcua': opcuans, 'uardf': UARDF})
    # Transform result in list of URIRefs
    return [URIRef(str(r['object'])) for r in result]


def get_all_objects_in_namespace(g, namespace, basens, opcuans):
    """Derives all opcua objects in a namespace

    Args:
        g (RDF Graph): graph to search in
        namespace (RDFURIRef): namespace to search in
    """
    query = """
    SELECT ?object WHERE {{
        BIND(<{namespace}> as ?namespace)
        ?object a uardf:Object .
        FILTER(
            STRSTARTS(STR(?object), STR(?namespace)) &&
                !REGEX(
                SUBSTR(STR(?object), STRLEN(STR(?namespace)) + 1),
                  "[/#]"
            )
        )
    }}
    """.format(namespace=namespace)
    result = g.query(query, initNs={'base': basens, 'opcua': opcuans, 'uardf': UARDF})
    # Transform result in list of URIRefs
    return [URIRef(str(r['object'])) for r in result]


def get_type_and_template(g, node, parentnode, basens, opcuans):
    """Derives the type definition and potential template definition

    Args:
        g (RDF Graph): graph to search in
        node (RDFURIRef): node to derive type and template
        parentnode (RDFURIRef): parent
    """
    query_type_and_template = """
    SELECT ?vartypenode ?templatenode WHERE {{
        BIND(<{node}> as ?node)
        BIND(<{parentnode}> as ?parentnode)
        ?node uardf:hasTypeDefinition ?vartype .
        ?vartypenode uardf:definesType ?vartype .
        ?node uardf:name ?browsename .
        OPTIONAL{{
            # The template is the parent type's member of the same QualifiedName (namespace and name): the
            # one the parent type reaches through the same semantic bridge as the parent reaches the node
            ?parentnode ?bridge ?node .
            ?bridge rdfs:subPropertyOf uardf:semanticBridgeReferenceType .
            ?parentnode uardf:hasTypeDefinition ?parenttype .
            ?parenttypenode uardf:definesType ?parenttype .
            ?parenttypenode opcua:HasComponent ?templatenode .
            ?parenttypenode ?bridge ?templatenode .
        }}
    }}
    """.format(node=node, parentnode=parentnode)
    result = g.query(query_type_and_template, initNs={'base': basens, 'opcua': opcuans, 'uardf': UARDF,
                                                      'rdfs': RDFS})
    typenode, templatenode = next(iter(result), (None, None))
    return typenode, templatenode


def get_rank_dimensions(graph, node, typenode, templatenode, basens, opcuans):
    value_rank = next(graph.objects(node, basens['hasValueRank']), None)
    array_dimensions = next(graph.objects(node, basens['hasArrayDimensions']), None)
    type_value_rank = next(graph.objects(typenode, basens['hasValueRank']), None) if typenode is not None else None
    type_array_dimensions = next(graph.objects(typenode, basens['hasArrayDimensions']), None) \
        if typenode is not None else None
    template_value_rank = next(graph.objects(templatenode, basens['hasValueRank']), None) \
        if templatenode is not None else None
    template_array_dimensions = next(graph.objects(templatenode, basens['hasArrayDimensions']), None) \
        if templatenode is not None else None
    if value_rank is None:
        if template_value_rank is not None:
            value_rank = template_value_rank
        else:
            value_rank = type_value_rank
    if value_rank is None:
        value_rank = Literal(-1)
    if array_dimensions is None:
        if template_array_dimensions is not None:
            array_dimensions = template_array_dimensions
        else:
            array_dimensions = type_array_dimensions
    return value_rank, array_dimensions


def extract_subgraph(graph, start_node, predicates=None):
    subgraph = Graph()
    visited = set()

    def traverse(node):
        if node in visited:
            return
        visited.add(node)
        # Get all triples where the node is the subject and with predicate match if defined
        pred = predicates.pop(-1) if predicates else None
        for s, p, o in graph.triples((node, pred, None)):
            if p == NGSILD['datasetId'] and str(o).endswith('@none'):
                o = URIRef('@none')
            subgraph.add((s, p, o))
            # Only traverse further if o is a resource (URI or blank node)
            if isinstance(o, (BNode)):
                traverse(o)
    traverse(start_node)
    return subgraph


def dump_without_prefixes(g, format='turtle'):
    data = g.serialize(format=format)
    if isinstance(data, bytes):
        data = data.decode("utf-8")

    if format == 'json-ld':
        # For JSON-LD, flatten the document to resolve blank nodes
        jdata = json.loads(data)
        flattened = jsonld.flatten(jdata)
        data = json.dumps(flattened, indent=2)
    elif format == 'turtle':
        # For Turtle, filter out lines that define prefixes
        data = "\n".join(
            line for line in data.splitlines()
            if not line.strip().startswith(("@prefix", "PREFIX"))
        )
    return data


def get_contentclass(contentclass, value, g, basens):
    query_instance = """
    PREFIX owl: <http://www.w3.org/2002/07/owl#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
    SELECT ?instance WHERE {{
        bind(<{type}> as ?type)
        bind({value} as ?value)
        ?instance a ?type .
        ?instance base:hasValueNode ?valueNode .
        ?valueNode base:hasEnumValue ?value .
        ?valueNode base:hasValueClass ?type .
    }}
    """.format(value=value, type=contentclass)
    result = g.query(query_instance,
                     initNs={'base': basens})
    foundclass = None
    if len(result) > 0:
        foundclass = list(result)[0].instance
    return foundclass


def quote_url(uri):
    return quote(uri)


def merge_attributes(instance, attributes):
    for key in attributes:
        instance[key] = attributes[key]


def get_prefixed(g, uri):
    prefixed = g.namespace_manager.normalizeUri(uri)
    # remove surrounding <> if it is a full URI
    if prefixed.startswith('<') and prefixed.endswith('>'):
        prefixed = prefixed[1:-1]
    return prefixed


def _normalize_v_major(url: str, *, ignore_query_fragment: bool = True) -> str:
    """
    Normalize versioned path segments so 'vN' and 'vN.x' collapse to 'vN'.
    Also lowercases scheme and host. Optionally strips query and fragment.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()

    path = _V_SEG_REGEX.sub(lambda m: f"/v{m.group('maj')}", parts.path)

    query = "" if ignore_query_fragment else parts.query
    fragment = "" if ignore_query_fragment else parts.fragment
    return urlunsplit((scheme, netloc, path, query, fragment))


def v_major_equivalent(url_a: str, url_b: str, *, ignore_query_fragment: bool = True) -> bool:
    """
    True if URLs are identical after collapsing 'vN.x' to 'vN' in path segments.
    """
    return _normalize_v_major(url_a, ignore_query_fragment=ignore_query_fragment) == \
        _normalize_v_major(url_b, ignore_query_fragment=ignore_query_fragment)


def extract_major_version(url: str) -> int | None:
    """
    Returns the first matched major version N from a 'vN' or 'vN.x' path segment, else None
    """
    m = _V_SEG_REGEX.search(urlsplit(url).path)
    return int(m.group('maj')) if m else None


def replace_type_of_node_iris(g: Graph, opcuans: Namespace, basens: Namespace, ig: Graph = None):
    """
    Replace the type of node IRIs with their respective type IRIs.
    Why is that needed? The OPC UA nodeset iris e.g. http://opcfoundation.org/UA/nodei1
    are not really types in the ontology sense. The real types are used in the JSON-LD instantiation.
    However, when the nodeids also containt the type definition, i.e. <node> a <type>, then the
    validator which combines the knowledge graph with the instance graph will get confused and validating
    the wrong structures.
    This is why all OPC UA nodes must not be typed other than being node-classes. In addition the nodes
    are describing types. That is why the instance will declare <node> uardf:hasTypeDefinition <type>.
    """
    query = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

        SELECT ?s ?o WHERE {
            ?s a ?o .
            ?o rdfs:subClassOf* opcua:BaseObjectType .
        }
    """
    construct_subClass = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX owl:  <http://www.w3.org/2002/07/owl#>

        CONSTRUCT {
          ?s rdfs:subClassOf ?o .
          ?s rdf:type owl:Class .
        }
        WHERE {
          { ?s rdfs:subClassOf ?o . }
          UNION
          { ?s a owl:Class . }
        }
    """

    # First, all classes and subclasses of the imported graph are retrieved because we
    # need to included them in the query.
    combined = Graph(store="Oxigraph")
    combined += g

    if ig is not None:
        subclasses = ig.query(construct_subClass).graph
        combined += subclasses

    query_result = combined.query(query, initNs={'opcua': opcuans, 'base': basens})
    for s, o in query_result:
        g.remove((s, RDF.type, o))
        g.add((s, UARDF['hasTypeDefinition'], o))


def restore_type_of_node_iris(ig: Graph, opcuans: Namespace, basens: Namespace):
    """
    Inverse of the replace_type_of_node_iris.
    This is transforming imported ontologies from uardf:hasTypeDefinition back to rdf:type.
    Note that this, in contrast to the replace function is applied to the imported
    ontologies in ig graph. Ontologies created before uardf:hasTypeDefinition use base:instanceOf.
    """
    query = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
                PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

                SELECT ?s ?p ?o WHERE {
                    VALUES ?p { uardf:hasTypeDefinition base:instanceOf }
                    ?s ?p ?o .
                }
    """
    query_result = ig.query(query, initNs={'opcua': opcuans, 'base': basens, 'uardf': UARDF})
    for s, p, o in query_result:
        ig.remove((s, p, o))
        ig.add((s, RDF.type, o))


class RdfUtils:
    def __init__(self, basens, opcuans):
        self.basens = basens
        self.opcuans = opcuans

    def isNodeclass(self, type):
        nodeclasses = [UARDF['Node'], UARDF['DataType'], UARDF['Object'], UARDF['ObjectType'],
                       UARDF['ReferenceType'], UARDF['Variable'], UARDF['VariableType'], UARDF['Method'],
                       UARDF['View']]
        return type in nodeclasses

    def isObjectNodeClass(self, type):
        return type == UARDF['Object']

    def isObjectTypeNodeClass(self, type):
        return type == UARDF['ObjectType']

    def isVariableNodeClass(self, type):
        return type == UARDF['Variable']

    def isMethodNodeClass(self, type):
        return type == UARDF['Method']

    def get_type(self, g, node):
        try:
            bindings = {'node': node}
            results = list(g.query(query_realtype, initBindings=bindings,
                                   initNs={'opcua': self.opcuans, 'base': self.basens, 'uardf': UARDF}))
            nodeclass = None
            type = None
            for result in results:
                if result[0] is not None:
                    nodeclass = result[0]
                elif result[1] is not None:
                    type = result[1]
            return (nodeclass, type)
        except Exception:
            print(f"Warning: Could not find nodeclass of class node {node}. This should not happen")
            return None, None

    def _interface_chain(self, g, node, interface_node):
        """The interface `interface_node` added to `node` and its supertypes up to BaseInterfaceType
        (exclusive), as [(URIRef type, URIRef typenode)]. When the interface is not a subtype of
        BaseInterfaceType, a warning, and the chain up to BaseObjectType (exclusive): its members are still
        validated."""
        chain = []
        curnode = interface_node
        curtype = next(g.objects(curnode, UARDF['definesType']), None)
        while curtype != self.opcuans['BaseInterfaceType'] and curtype is not None:
            if curtype == self.opcuans['BaseObjectType']:
                warnmsg = f"Interface added to {node} is not subtype of BaseInterfaceType."
                print_warning('interface_not_subtype_of_interfacetype', warnmsg)
                break
            chain.append((curtype, curnode))
            curtype = next(g.objects(curtype, RDFS.subClassOf), None)
            curnode = next(g.subjects(UARDF['definesType'], curtype), None)
        return chain

    def get_interfaces(self, g, node):
        """Get all interfaces with their corresponding typenodes: every interface added to `node` by
           HasInterface, each followed by its supertypes up to BaseInterfaceType.

           Cannot be done with a query since the order matters
        Args:
            g (Graph): Graph which contains the interface node
            node (URIRef): typenode to start scanning

        Returns:
            : [(URIRef type, URIRef node)]: type, node (instance declaration/type), type
        """
        supertypes = []
        for interface_node in sorted(g.objects(node, self.opcuans['HasInterface']), key=str):
            supertypes += self._interface_chain(g, node, interface_node)
        return supertypes

    def get_type_interfaces(self, g, node):
        """The interfaces a type node implements (HasInterface), as their classes. An interface which is no
        subtype of BaseInterfaceType is reported as by get_interfaces and still counts, so that its members are
        validated.

        A type is a subclass of every interface it implements: the members of an interface are validated by
        the interface's own shape, which applies through rdfs:subClassOf, instead of being copied into the
        shape of the type.

        Args:
            g (Graph): Graph which contains the type and interface nodes
            node (URIRef): typenode

        Returns:
            [(URIRef interfacetype, URIRef interfacenode)]
        """
        interfaces = []
        for interface_node in sorted(g.objects(node, self.opcuans['HasInterface']), key=str):
            chain = self._interface_chain(g, node, interface_node)
            if chain:
                interfaces.append(chain[0])
        return interfaces

    def get_all_supertypes_and_interfaces(self, g, instancetype, node, type_interfaces=True):
        """Find the supertypes and interfaces to build the Fully Inherited Instance Declaration Hierarchy

           This can not be implemented by a sparql query since the order of the results is important
        Args:
            g (Graph): Graph containing the type and interface hierarchy
            instancetype (URIRef): The type to create the list of supertypes/interfaces
            node (URIRef): type node or instance declaration
            type_interfaces (bool): Whether the interfaces of the types are part of the hierarchy. The
                interfaces an instance declaration adds are always part of it.

        Returns:
            [(URIRef type, URIRef node)]: type, node (instance declaration/type)
        """
        supertypes = []

        curtype = URIRef(instancetype)
        curnode = node
        cur_typenode = next(g.objects(URIRef(node), UARDF['definesType']), None)
        if cur_typenode is None:
            # node is not instancetype definition
            cur_typenode = next(g.subjects(UARDF['definesType'], URIRef(curtype)))
            supertypes.append((None, curnode))
            interfaces = self.get_interfaces(g, curnode)
            supertypes += interfaces
            curnode = cur_typenode

        while curtype != self.opcuans['BaseObjectType'] and curtype is not None:
            supertypes.append((curtype, curnode))
            if type_interfaces:
                supertypes += self.get_interfaces(g, curnode)
            curtype = next(g.objects(curtype, RDFS.subClassOf), None)
            if curtype is None:
                continue
            curnode = next(g.subjects(UARDF['definesType'], curtype), None)
        return supertypes

    def get_interface_subclasses(self, g):
        """(type, interface) for every type which implements an interface: the type is a subclass of it.

        Args:
            g (Graph): Graph containing the types and interfaces

        Returns:
            [(URIRef type, URIRef interfacetype)], sorted
        """
        result = set()
        for typenode, _, _ in g.triples((None, self.opcuans['HasInterface'], None)):
            typeclass = next(g.objects(typenode, UARDF['definesType']), None)
            if typeclass is None:
                continue  # an instance declaration or an instance: its interfaces are additions
            for interfacetype, _ in self.get_type_interfaces(g, typenode):
                result.add((typeclass, interfacetype))
        return sorted(result, key=lambda pair: (str(pair[0]), str(pair[1])))

    def get_modelling_rule(self, graph, node, shacl_rule, instancetype):
        use_generic_placeholder = False
        is_optional = None
        try:
            modelling_node = next(graph.objects(node, self.opcuans['HasModellingRule']))
            modelling_rule = parse_expanded_nodeid(next(graph.objects(modelling_node, UARDF['nodeId'])))[3]
            if int(modelling_rule) == modelling_nodeid_optional:
                is_optional = True
            elif int(modelling_rule) == modelling_nodeid_mandatory:
                is_optional = False
            elif int(modelling_rule) == modelling_nodeid_optional_placeholder:
                is_optional = True
                use_generic_placeholder = True
            elif int(modelling_rule) == modelling_nodeid_mandatory_placeholder:
                is_optional = False
                use_generic_placeholder = True
        except Exception:
            pass
        if shacl_rule is not None:
            shacl_rule['optional'] = is_optional
            shacl_rule['array'] = use_generic_placeholder
        return is_optional, use_generic_placeholder

    def get_declared_browse_names(self, graph, typeclass, ignored_references=()):
        """Browse names of the instance declarations a type defines, inherited ones and those of
        its interfaces included.

        Args:
            graph (Graph): Graph containing the types
            typeclass (URIRef): The type (class)
            ignored_references (iterable): Hierarchical references which are not considered

        Returns:
            set(str): The browse names (uardf:browseName) of the declarations
        """
        typenode = next(graph.subjects(UARDF['definesType'], URIRef(typeclass)), None)
        if typenode is None:
            return set()
        names = set()
        for _, curnode in self.get_all_supertypes_and_interfaces(graph, typeclass, typenode):
            if curnode is None:
                continue
            for reference, child in self.get_all_subreferences(graph, curnode, self.opcuans['HasChild']):
                if reference in ignored_references:
                    continue
                browse_name = next(graph.objects(child, UARDF['browseName']), None)
                if browse_name is not None:
                    names.add(str(browse_name))
        return names

    def get_added_children(self, graph, declaration, typeclass, ignored_references=()):
        """Children which an instance declaration declares beyond what its type defines.

        A child counts as added when it has a modelling rule, is no Method and its browse name is not
        declared by the type (or its supertypes and interfaces).

        Args:
            graph (Graph): Graph containing the types and declarations
            declaration (URIRef): The instance declaration (e.g. an object child of a type)
            typeclass (URIRef): The type definition of the declaration
            ignored_references (iterable): Hierarchical references which are not considered

        Returns:
            list((URIRef, URIRef)): (reference, child) of the added children, sorted by browse name
        """
        declared = self.get_declared_browse_names(graph, typeclass, ignored_references)
        added = []
        for reference, child in self.get_all_subreferences(graph, declaration, self.opcuans['HasChild']):
            if reference in ignored_references:
                continue
            if next(graph.objects(child, self.opcuans['HasModellingRule']), None) is None:
                continue
            if (child, RDF.type, UARDF['Method']) in graph:
                continue
            browse_name = next(graph.objects(child, UARDF['browseName']), None)
            if browse_name is None or str(browse_name) in declared:
                continue
            added.append((str(browse_name), reference, child))
        return [(reference, child) for _, reference, child in sorted(added, key=lambda entry: entry[0])]

    def get_all_subreferences(self, graph, node, reference):
        """Get non-hierarchical references

        Args:
            graph (Graph)): Graph to search in
            node (URIRef): Node to start searching
            reference (URIRef): Reference superclass

        Returns:
            list(URIRef): List of References found for the node
        """
        query_generic_references = """
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

        select ?reference ?target where {
            ?node ?reference ?target .
            ?reference rdfs:subPropertyOf* ?superclass .
        }
        """
        bindings = {'node': node, 'superclass': reference}
        result = graph.query(query_generic_references, initBindings=bindings, initNs={'opcua': self.opcuans})
        results = []
        if len(result) > 0:
            results = list(result)
        return results

    def get_ignored_references(self, graph):
        query_ignored_references = """
            PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

            SELECT ?subclass WHERE {
                VALUES ?reference {
                    opcua:GeneratesEvent
                    opcua:HasEventSource
                    opcua:HasModellingRule
                    opcua:HasInterface
                }
                    ?subclass rdfs:subPropertyOf* ?reference .
            }
            """
        result = graph.query(query_ignored_references, initNs={'opcua': self.opcuans})
        first_elements = [t[0] for t in set(result)]
        return first_elements

    def get_machinery_nodes(self, g):
        query_machines = """
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
            SELECT ?machine ?type WHERE {
                ?machine_folder uardf:hasTypeDefinition opcua:FolderType .
                ?machine_folder uardf:nodeId "nsu=http://opcfoundation.org/UA/Machinery/;i=1001" .
                OPTIONAL{?machine_folder opcua:Organizes ?machine .}
                OPTIONAL{?machine_folder opcua:HasComponent ?machine .}
                ?machine uardf:hasTypeDefinition ?type .
            }
        """
        result = g.query(query_machines,
                         initNs={'base': self.basens, 'machinery': MACHINERY, 'opcua': self.opcuans, 'uardf': UARDF})
        foundmachines = None
        if len(result) > 0:
            foundmachines = list(result)
        return foundmachines

    def get_object_types_from_namespace(self, g, entity_namespace):
        query_instance = """
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        SELECT distinct ?type WHERE {{
            bind("{prefix}" as ?prefix)
            ?x a uardf:Object .
            FILTER(STRSTARTS(STR(?x), ?prefix))
            ?x uardf:hasTypeDefinition ?type .
        }}
        """.format(prefix=str(entity_namespace))
        result = g.query(query_instance,
                         initNs={'opcua': self.opcuans, 'uardf': UARDF})
        foundtypes = None
        if len(result) > 0:
            foundtypes = [elem[0] for elem in list(result)]
        return foundtypes

    def generate_node_id(self, graph, rootentity, node, id):
        """IRI of the entity (real instance) of a node: <prefix><base64url(canonical ExpandedNodeId)>.

        The entity is related to, but not the same as the node: the node IRI is <namespace URI> + the same
        encoded string. The default prefix is urn:uaentity:, id overrides it. uardf:nodeId has no server URI, the
        ExpandedNodeId of a dynamic node gets it from uardf:serverUri (svu=), so entity ids of different servers do
        not collide.
        """
        nodeid = next(graph.objects(node, UARDF['nodeId']), None)
        if nodeid is None:
            return None
        server_uri, namespace_uri, idt, identifier = parse_expanded_nodeid(nodeid)
        server_uri = server_uri or next(graph.objects(node, UARDF['serverUri']), None)
        expanded_nodeid = expanded_nodeid_string(canonical_nodeid(idt, identifier), namespace_uri,
                                                 str(server_uri) if server_uri is not None else None)
        prefix = id if id is not None else ENTITY_ID_PREFIX
        return URIRef(f'{prefix}{base64url_nopad(expanded_nodeid)}')

    def get_nodeid_and_idtype(self, graph, node):
        """Identifier and identifier type (base:numericID, ...) of a node from its uardf:nodeId"""
        expanded_nodeid = next(graph.objects(node, UARDF['nodeId']), None)
        if expanded_nodeid is None:
            return 'unknown', 'unknown'
        _, _, idt, identifier = parse_expanded_nodeid(expanded_nodeid)
        idtypes = {'i': 'numericID', 's': 'stringID', 'g': 'guidID', 'b': 'opaqueID'}
        return identifier, self.basens[idtypes[idt]]

    def get_semantic_bridge(self, g, subject, object):
        result = None
        semantic_relationship_type = self.get_semantic_relationship_type()
        for predicate in g.predicates(subject, object):
            if (predicate, RDFS.subPropertyOf, semantic_relationship_type) in g:
                result = predicate
                break
        return result

    def get_semantic_relationship_type(self):
        return UARDF['semanticBridgeReferenceType']

    def get_root_property_of_semantic_bridge(self):
        return self.opcuans[ROOT_PROPERTY_OF_SEMANTIC_BRIDGE]


class OntologyLoader:
    def __init__(self, verbose=False):
        self.ig = Graph()
        self.loaded_ontologies = set()  # Track loaded ontology IRIs
        self.visited_files = set()  # Track visited files/URLs
        self.verbose = verbose

    def init_imports(self, base_ontologies):
        for file in base_ontologies:
            self.load_ontology(file)

    def get_graph(self):
        return self.ig

    def load_ontology(self, ontology):
        ontology_str = str(ontology)

        # Check if the file has already been visited
        if ontology_str in self.visited_files:
            return

        # Load the ontology into a temporary graph
        hgraph = Graph()
        hgraph.parse(ontology)
        self.visited_files.add(ontology_str)

        # Find the ontology URI (subject of type owl:Ontology)
        ontology_iri = None
        for s in hgraph.subjects(RDF.type, OWL.Ontology):
            ontology_iri = str(s)  # Convert to string for comparison
            break

        # If the ontology has an IRI, use it to track loaded ontologies
        if ontology_iri and ontology_iri in self.loaded_ontologies:
            return

        # If no IRI is found, fall back to using the file/URL location
        if ontology_iri is None:
            ontology_iri = ontology_str

        # Add the ontology IRI to the loaded set
        self.loaded_ontologies.add(ontology_iri)

        # Add triples to the main graph
        if self.verbose:
            print(f"Importing {ontology_iri} from url {ontology}.")
        self.ig += hgraph

        # Find owl:imports and load them recursively
        for imported_ontology in hgraph.objects(None, OWL.imports):
            imported_ontology_str = str(imported_ontology)
            if imported_ontology_str not in self.loaded_ontologies and imported_ontology_str not in self.visited_files:
                self.load_ontology(imported_ontology)
