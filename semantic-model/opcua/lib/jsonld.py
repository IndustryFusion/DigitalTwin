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

import decimal
import json
from rdflib import Graph, BNode, URIRef, Literal
from rdflib.namespace import XSD, RDF
from rdflib.collection import Collection
import operator
from functools import reduce
from lib.utils import is_subclass, ngsild_context, NULL_IRI, UARDF, RdfUtils, \
    DEFAULT_NODEID, DEFAULT_ENUMERATION_INSTANCE


from pyld import jsonld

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


def nested_json_from_graph(g, root=None):
    """
    Convert an rdflib graph to a single nested JSON object.

    This function:
      - Serializes the graph to JSON‑LD.
      - Flattens the JSON‑LD.
      - Recursively inlines blank node references.
      - Removes the "@id" field for blank nodes.

    If a root is not provided, it selects the first non‑blank node as the root.
    """
    # Step 1: Serialize and flatten
    data = g.serialize(format='json-ld')
    if isinstance(data, bytes):
        data = data.decode('utf-8')
    jdata = json.loads(data)
    flattened = jsonld.flatten(jdata)

    # Build a mapping from @id to node definition.
    node_map = {node["@id"]: node for node in flattened if "@id" in node}

    def inline_node(node, visited=None):
        """
        Recursively inline blank node references.

        If the node's @id starts with "_:" (i.e. it is a blank node),
        its @id is omitted in the output.
        The visited set prevents infinite recursion in cyclic graphs.
        """
        if visited is None:
            visited = set()

        node_id = node.get("@id")
        # For blank nodes, prevent infinite loops.
        if node_id and node_id.startswith("_:"):
            if node_id in visited:
                return {}  # Avoid cycle by returning an empty dict.
            visited.add(node_id)

        # For non-blank nodes, optionally include the @id.
        result = {}
        if node_id and not node_id.startswith("_:"):
            result["@id"] = node_id

        # Process each key/value.
        for key, value in node.items():
            if key == "@id":
                continue  # Skip the @id for blank nodes.
            if isinstance(value, list):
                new_list = []
                for item in value:
                    if isinstance(item, dict) and "@id" in item:
                        if item["@id"].startswith("_:"):
                            # Inline the blank node content and remove its id.
                            bn = node_map.get(item["@id"], item)
                            new_list.append(inline_node(bn, visited.copy()))
                        else:
                            new_list.append(inline_node(item, visited.copy()))
                    else:
                        new_list.append(item)
                # Optionally collapse single-item lists.
                result[key] = new_list[0] if len(new_list) == 1 else new_list
            elif isinstance(value, dict):
                if "@id" in value:
                    if value["@id"].startswith("_:"):
                        bn = node_map.get(value["@id"], value)
                        result[key] = inline_node(bn, visited.copy())
                    else:
                        result[key] = inline_node(value, visited.copy())
                else:
                    result[key] = value
            else:
                result[key] = value
        return result

    # Step 3: Determine a root node if not provided.
    if root is None:
        # Choose a node that is not a blank node.
        for node in flattened:
            if "@id" in node and not node["@id"].startswith("_:"):
                root = node["@id"]
                break
        if root is None:
            # If all nodes are blank, fall back to the first one.
            root = flattened[0]["@id"]

    root_node = node_map.get(root)
    if not root_node:
        raise ValueError("Specified root node not found in the graph.")

    # Step 4: Inline the root node to create one nested JSON object.
    nested = inline_node(root_node)
    return nested


def get_context_namespaces(context_url):
    """Retrieve the namespaces defined in a JSON-LD context document.

    Args:
        context_url (str): The URL of the JSON-LD context document.

    Returns:
        Graph: An rdflib Graph with the respective namespaces.
    """
    dummy = {
        "@context": context_url,
        "@id": "ex:Dummy",
        "schema:name": "placeholder"
    }
    g = Graph()
    g.parse(data=json.dumps(dummy), format="json-ld")
    return g


class JsonLd:
    def __init__(self, basens, opcuans):
        self.instances = []
        self.opcuans = opcuans
        self.basens = basens
        self.rdfutils = RdfUtils(basens=basens, opcuans=opcuans)

    def add_instance(self, instance):
        self.instances.append(instance)

    def serialize(self, filename):
        with open(filename, 'w') as f:
            json.dump(self.instances, f, ensure_ascii=False, indent=4)

    def dump_context(self, filename, namespaces):
        jsonld_context = {
            "@context": [
                namespaces,
                ngsild_context
            ]
        }
        with open(filename, "w") as f:
            json.dump(jsonld_context, f, indent=2)

    @staticmethod
    def map_datatype_to_jsonld(g, data_type, opcuans):
        if data_type is None:
            return None, None
        boolean_types = [opcuans['Boolean']]
        integer_types = [opcuans['Integer'],
                         opcuans['Int16'],
                         opcuans['Int32'],
                         opcuans['Int64'],
                         opcuans['SByte'],
                         opcuans['UInteger'],
                         opcuans['UInt16'],
                         opcuans['UInt32'],
                         opcuans['UInt64'],
                         opcuans['Byte']]
        number_types = [opcuans['Decimal'],
                        opcuans['Double'],
                        opcuans['Duration'],
                        opcuans['Float']]
        string_types = [opcuans['LocalizedText'],
                        opcuans['String'],
                        opcuans['DateString'],
                        opcuans['DecimalString'],
                        opcuans['NormalizedString'],
                        opcuans['SemanticVersionString'],
                        opcuans['UriString'],
                        opcuans['UtcTime']]
        mixed_numeric_types = [opcuans['Number']]
        if data_type in boolean_types:
            return [XSD.boolean], None
        if data_type in integer_types:
            return [XSD.integer], None
        if data_type in number_types:
            return [XSD.double], None
        if data_type in string_types:
            return [XSD.string], None
        if data_type in mixed_numeric_types:
            return [XSD.double, XSD.integer], None
        if data_type == opcuans['DateTime']:
            return [XSD.dateTime], None
        if is_subclass(g, data_type, opcuans['Enumeration']):
            return [XSD.enumeration], None
        if data_type == opcuans['NodeId']:
            return [UARDF['Node']], None
        return [RDF.JSON], None

    @staticmethod
    def get_ngsild_property(value, datatype=None):
        is_list = False
        if value == RDF.nil:
            value = []
        if isinstance(value, dict):
            if '@value' in value:
                pass
            elif '@list' in value:
                is_list = True
            else:
                return {
                    'type': 'JsonProperty',
                    'json': value
                }
        if isinstance(value, list) or is_list:
            new_list = []
            for item in value:
                if isinstance(item, URIRef):
                    new_list.append({'@id': str(item)})
                elif isinstance(item, Literal):
                    new_list.append(item.toPython())
                else:
                    new_list.append(item)
            value = new_list
            if datatype and RDF.JSON in datatype:
                # An array of structures is one JsonProperty holding the JSON array
                return {
                    'type': 'JsonProperty',
                    'json': value
                }
            else:
                return {
                    'type': 'ListProperty',
                    "valueList": value
                }
        if isinstance(value, Literal):
            value = value.toPython()
        if isinstance(value, URIRef):
            value = {'@id': str(value)}
        return {
            'type': 'Property',
            'value': value
        }

    @staticmethod
    def get_ngsild_relationship(relationship):
        return {
            'type': 'Relationship',
            'object': relationship
        }

    @staticmethod
    def get_ngsild_vocab(vocabulary_term):
        return {
            'type': 'VocabProperty',
            'vocab': vocabulary_term
        }

    @staticmethod
    def get_default_value(datatypes, orig_datatype=None, value_rank=None, array_dimensions=None, g=Graph()):
        datatype = None
        if isinstance(datatypes, list) and len(datatypes) > 0:
            datatype = datatypes[0]
        if orig_datatype is not None and (datatype is None or len(datatype) == 0):
            datatype = orig_datatype
        data_value = None
        if datatype == XSD.integer:
            data_value = 0
        elif datatype == XSD.double or datatype == URIRef('http://opcfoundation.org/UA/Number'):
            data_value = 0.0
        elif datatype == XSD.string:
            data_value = ''
        elif datatype == XSD.boolean:
            data_value = False
        elif datatype == RDF.JSON:
            data_value = {}
        elif datatype == XSD.dateTime:
            data_value = {'@value': '1970-01-01T00:00:00', '@type': 'xsd:dateTime'}
        else:
            if datatype is not None:
                print(f'Warning: unknown default value for datatype {datatype}')
            data_value = 'null'
        if value_rank is None or int(value_rank) < 0:
            return JsonLd.typed_number(data_value, datatypes)
        data_array_value = []
        if array_dimensions is not None:
            array_length = 0
            ad = Collection(g, array_dimensions)
            if len(ad) > 0:
                array_length = reduce(operator.mul, (item.toPython() for item in ad), 1)
            if array_length > 0:
                data_array_value = [data_value] * array_length
        return data_array_value

    @staticmethod
    def typed_number(value, datatypes):
        """A scalar `value` in the form contracts/typed-literals asks for (#961).

        JSON-LD 1.1 makes a plain whole number an xsd:integer, 80.0 included,
        so a variable that is an xsd:double alone -- Float, Double, Decimal,
        Duration -- gets every value declared, with the full XSD IRI: the
        context is chosen at deployment and need not define `xsd`. A variable
        that admits integers too (Number: double or integer) stays plain, a
        whole value as an integer. Anything else is returned as it is. Lists
        are not passed here: their items stay plain.
        """
        if isinstance(value, decimal.Decimal):
            value = float(value)   # an xsd:decimal literal; not JSON-serialisable as it is
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value
        if isinstance(datatypes, list) and datatypes == [XSD.double]:
            return {'@value': float(value), '@type': str(XSD.double)}
        if isinstance(datatypes, list) and XSD.double in datatypes and XSD.integer in datatypes:
            if isinstance(value, float) and value.is_integer():
                return int(value)
        return value

    def get_default_iri(self, datatype, value_rank=None, array_dimensions=None, g=Graph()):
        if datatype == self.opcuans['NodeId']:
            data_value = DEFAULT_NODEID
        elif isinstance(datatype, list) and \
                (self.opcuans['Enumeration'] in datatype or XSD.enumeration in datatype):
            data_value = DEFAULT_ENUMERATION_INSTANCE
        else:
            data_value = NULL_IRI
        if value_rank is None or int(value_rank) < 0:
            return data_value
        data_array_value = []
        if array_dimensions is not None:
            array_length = 0
            ad = Collection(g, array_dimensions)
            if len(ad) > 0:
                array_length = reduce(operator.mul, (item.toPython() for item in ad), 1)
            if array_length > 0:
                data_array_value = [data_value] * array_length
        return data_array_value

    @staticmethod
    def get_value(g, value, datatypes):
        # values can be arrays or scalar, so remember first datatype and apply it
        # later to scalar or array
        if datatypes is None:
            # this is a theoretical fallback. It is to catch nodesets
            # which do not have a datatype
            try:
                value = json.loads(value)
            except Exception:
                pass
            if isinstance(value, Literal):
                value = value.toPython()
            return value
        cast = None
        datatype = None
        # Find the best matching datatype in case there are more options
        if len(datatypes) == 1:
            datatype = datatypes[0]
        else:
            for dt in datatypes:
                if value.datatype == dt:
                    datatype = dt
                    break
        if datatype is None:
            print(f"Warning: Could not matchining datatype out of {datatypes} for value {value}. \
Is there a data mismatch?")
            datatype = datatypes[0]
        if datatype == XSD.integer:
            cast = int
        if datatype == XSD.double:
            cast = float
        if datatype == XSD.string:
            cast = str
        if datatype == XSD.boolean:
            cast = bool
        if isinstance(value, BNode):
            try:
                collection = Collection(g, value)
                json_list = [item.toPython() if isinstance(item, Literal) else item for item in collection]
                try:
                    if datatype == RDF.JSON:
                        json_list = [json.loads(item) for item in json_list]
                except Exception:
                    pass
                return json_list
            except Exception:
                print("Warning: BNode which is not an rdf:List cannot be converted into a value")
                return None
        elif value == RDF.nil:
            return []
        if cast is not None:
            return JsonLd.typed_number(value.toPython(), datatypes)
        if datatype == RDF.JSON:
            try:
                value = json.loads(value)
            except Exception:
                pass
            return value
        if datatype == XSD.dateTime:
            return {'@value': str(value), '@type': 'xsd:dateTime'}
        return str(value)
