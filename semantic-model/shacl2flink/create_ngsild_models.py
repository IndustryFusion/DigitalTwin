#
# Copyright (c) 2022 Intel Corporation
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

from rdflib import BNode, XSD, Literal, RDF, URIRef
import json
import os
import sys
import argparse
import lib.utils as utils
import lib.configs as configs
from lib.utils import NGSILD
from lib.shacl_properties_to_sql import NUMERIC_XSD_TYPES


def parse_args(args=sys.argv[1:]):
    parser = argparse.ArgumentParser(description='create_ngsild_models.py \
                                                  <shacl.ttl> <knowledge.ttl> \
                                                  <model.jsonld>')

    parser.add_argument('shaclfile', help='Path to the SHACL file')
    parser.add_argument('knowledgefile', help='Path to the knowledge file')
    parser.add_argument('modelfile', help='Path to the model file')
    parsed_args = parser.parse_args(args)
    return parsed_args


# Every attribute of every typed node. The type test is an EXISTS inside each
# branch, not a join with the UNION as a whole: the same rows under DISTINCT
# (the type is not projected), but answered from the attribute triples instead
# of joining every typed node of shapes, knowledge and model with every
# attribute, which is a cross product on a large package.
attributes_query = """
# A value that is a blank node (a JSON object, the geometry of a GeoProperty) is no literal: '@blank' (#1097).
# Every sub-attribute (observedAt, datasetId, unitCode) is read from the attribute instance ?attr itself.
# Correlating them through the value instead merged an instance without a datasetId into an instance with
# a datasetId and an equal value: both then carried that datasetId and collapsed into one row.
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX sh: <http://www.w3.org/ns/shacl#>
SELECT DISTINCT (?a as ?entityId) (?b as ?name) (?e as ?type) (IF(bound(?g), IF(isIRI(?g), '@id', '@value'), IF(isIRI(?f), '@id', IF(isBlank(?f), '@blank', '@value'))) as ?nodeType)
(datatype(?f) as ?valueType) (?f as ?hasValue) (?g as ?hasObject) (?h as ?hasValueList) (?i as ?hasJSON) ?observedAt ?index ?unitCode
where {
  {
    ?attr ngsild:hasObject ?g .
    ?a ?b ?attr .
    FILTER EXISTS { ?a a ?subclass }
    VALUES ?e {ngsild:Relationship} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
  }
  UNION
  {
    ?attr ngsild:hasValue ?f .
    ?a ?b ?attr .
    FILTER EXISTS { ?a a ?subclass }
    VALUES ?e {ngsild:Property} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
  }
  UNION
  {
    ?attr ngsild:hasValueList ?h .
    ?a ?b ?attr .
    FILTER EXISTS { ?a a ?subclass }
    VALUES ?e {ngsild:ListProperty} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
  }
  UNION
  {
    ?attr ngsild:hasJSON ?i .
    ?a ?b ?attr .
    FILTER EXISTS { ?a a ?subclass }
    VALUES ?e {ngsild:JsonProperty} .
    OPTIONAL{?attr ngsild:observedAt ?observedAt .} .
    OPTIONAL{?attr ngsild:datasetId ?index .} .
    OPTIONAL{?attr ngsild:unitCode ?unitCode .} .
  }
}
order by ?observedAt
"""  # noqa: E501

ngsild_tables_query_noinference = """
PREFIX iff: <https://industry-fusion.com/types/v0.9/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX sh: <http://www.w3.org/ns/shacl#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>

SELECT DISTINCT ?id ?type ?field ?tabletype
where {
    ?nodeshape a sh:NodeShape .
    ?nodeshape sh:targetClass ?basetype .
    ?id a ?type .
    ?type rdfs:subClassOf* ?basetype .
    ?tabletype rdfs:subClassOf* ?basetype .
    ?type rdfs:subClassOf* ?tabletype .
    # A property shape reached through any number of connectives counts, not
    # only one written directly on the node shape. A shape that puts all of
    # its constraints inside sh:or/sh:and/sh:xone/sh:not otherwise produced no
    # entity row at all -- and with no entity there is nothing for validation
    # to join against, so every constraint on it silently never fired.
    ?nodeshape (((sh:or|sh:and|sh:xone)/rdf:rest*/rdf:first)|sh:not)*/sh:property [ sh:path ?field ;] .
    FILTER(?tabletype != rdfs:Resource && ?tabletype != owl:Thing && ?tabletype != owl:Nothing )
    }
    ORDER BY ?id STR(?field)
"""


def value_as_sent(value):
    """A property's value as the text the checks compare.

    Numbers and booleans keep the Python text the checks are written against.
    A literal of any other declared datatype keeps its lexical form, which is
    the text the bridge sends to Flink: toPython() would turn an xsd:gYear
    "2020" into the date 2020-01-01, so sh:hasValue and the other text checks
    saw a different value on SQLite than on Flink (#1044). (rdflib still
    normalises some lexical forms when it reads the model, an xsd:dateTime's Z
    into +00:00; that is not changed here.)
    """
    datatype = getattr(value, 'datatype', None)
    if isinstance(value, Literal) and datatype is not None \
            and datatype != XSD.boolean and str(datatype) not in NUMERIC_XSD_TYPES:
        return Literal(str(value))
    return value


def nullify(field):
    """
    Render a value as a SQL literal, or NULL.

    The quote doubling is not decoration. Without it a value containing an
    apostrophe -- or a list of strings, which used to be rendered with Python
    repr and so arrived full of single quotes -- closed the string early and
    the whole INSERT failed to parse. sqlite3 reports that on stderr and the
    build does not check it, so every attribute of that model silently
    vanished and validation then had nothing to check.
    """
    if field is None:
        return 'NULL'
    return "'" + str(field.toPython()).replace("'", "''") + "'"


class StringIndexer:
    def __init__(self):
        self.id_to_index_map = {}

    def add_or_get_index(self, id, string):
        # Initialize the id in the map if it doesn't exist
        if id not in self.id_to_index_map:
            self.id_to_index_map[id] = {'string_to_index': {}, 'current_index': 0}

        id_map = self.id_to_index_map[id]
        # If the string is already known for this id, return its index
        if string in id_map['string_to_index']:
            return id_map['string_to_index'][string]
        # Otherwise, assign a new index, increment the counter, and return it
        else:
            id_map['string_to_index'][string] = id_map['current_index']
            id_map['current_index'] += 1
            return id_map['string_to_index'][string]


def get_entity_id_and_parentId(node, name, target_datasetId, g):
    # go up the graph to find entityId and construct parentId
    id = ''
    entityId = node
    if target_datasetId is None:
        target_datasetId = '@none'
    while type(entityId) == BNode:
        try:
            datasetId = next(g.objects(entityId, NGSILD.datasetId), '@none')
            uptriples = next(g.triples((None, None, entityId)))
            entityId = uptriples[0]
            id = f'\\{uptriples[1]}\\{datasetId}{id}'
        except Exception:
            entityId = None
            break
    if id != '':
        parentId = f'\'{entityId}{id}\''
        id = f'{entityId}{id}\\{name}\\{target_datasetId}'
    else:
        id = f'{entityId}\\{name}\\{target_datasetId}'
        parentId = 'CAST(NULL as STRING)'
    return id, entityId, parentId


UNIT_CODE = str(NGSILD) + 'unitCode'


def unit_code_row(attribute_id, entity_id, unit_code, observed_at):
    """The unitCode sub-attribute row under an attribute, as the bridge emits it.

    The Debezium bridge carries an attribute's unitCode also as a sub-attribute
    row named by the unitCode IRI, a Property with the code as its value, node
    type @value, no value type and datasetId @none (shacl2flink/unit-codes);
    the unit rules are checked on it. Its id and parentId are built as for any
    other sub-attribute here: the attribute's id is the parent, the row's own
    id is parent\\name\\datasetId.

    The bridge gives the row no observation time from the broker; it stamps it
    when it emits it, so the latest emitted unit wins. The model's attribute
    instances are emitted in observedAt order, so the instance's observedAt
    stands in for that time here: of two instances of one attribute with
    different units, the later one's unit wins, as on the platform.

    `attribute_id` is the attribute's id unquoted, `unit_code` and
    `observed_at` are SQL literals.
    """
    return ("('" + attribute_id + "\\" + UNIT_CODE + "\\@none', '" + attribute_id + "', '" + entity_id +
            "', '" + UNIT_CODE + "', '@value', CAST(NULL AS STRING), 'https://uri.etsi.org/ngsi-ld/Property', " +
            unit_code + ", '@none', CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), "
            "CAST(NULL AS BOOLEAN), " + observed_at + ", CURRENT_TIMESTAMP)")


def add_untargeted_entities(model, tables):
    """Add an entity row for each entity of the model not in tables yet.

    An entity is a typed IRI node of the model graph; attributes are blank
    nodes. An entity with several types gets one row, with the type first in
    IRI order.
    """
    known = {id for ids in tables.values() for id in ids}
    for id, type in sorted(model.subject_objects(RDF.type)):
        idstr = str(id)
        if not isinstance(id, URIRef) or idstr in known:
            continue
        known.add(idstr)
        key = utils.camelcase_to_snake_case(utils.strip_class(str(type)))
        tables.setdefault(key, {})[idstr] = [idstr, str(type), 'CAST(NULL as BOOLEAN)', 'CURRENT_TIMESTAMP']


def main(shaclfile, knowledgefile, modelfile, output_folder='output'):
    utils.create_output_folder(output_folder)
    with open(os.path.join(output_folder, "ngsild-models.sqlite"), "w")\
            as sqlitef:
        g = utils.load_graph(shaclfile)
        model = utils.load_graph(modelfile)
        knowledge = utils.load_graph(knowledgefile)
        # One Oxigraph store, so its SPARQL engine answers the queries:
        # rdflib's engine is many times slower for them on a large package.
        attributes_model = utils.union_graph(model, g, knowledge)
        entity_table_name = configs.kafka_topic_ngsi_prefix_name
        qres = attributes_model.query(attributes_query)
        # Collect the rows and sort the finished text. Sorting the query result
        # is not enough: two rows can share every binding this query projects
        # and still differ once the id and parentId are derived, and a stable
        # sort then just preserves whatever order the store happened to yield.
        attribute_rows = []
        for entityId, name, type, nodeType, valueType, hasValue, \
                hasObject, hasValueList, hasJSON, observedAt, index, unitCode in qres:
            id, entityId, parentId = get_entity_id_and_parentId(entityId, name, index, attributes_model)

            if index is None:
                current_dataset_id = "'@none'"
            else:
                current_dataset_id = f"'{index}'"
            # A string declares no type, as the bridge sees it: it sets
            # valueType only for an explicit @type, and a JSON string has
            # none. The Oxigraph store gives every plain literal xsd:string,
            # so without this a number sent as a string -- the live path's
            # "80.0" -- failed every numeric shape here and passed on Flink
            # (#958). A string declared xsd:string looks the same in the
            # store and is read as a plain one.
            if valueType == XSD.string:
                valueType = None
            valueType = nullify(valueType)
            attributeValue = nullify(None)
            unitCode = nullify(unitCode)
            if str(type) == 'https://uri.etsi.org/ngsi-ld/Relationship':
                attributeValue = nullify(hasObject)
            elif str(type) == 'https://uri.etsi.org/ngsi-ld/Property':
                attributeValue = nullify(value_as_sent(hasValue))
                if valueType is None and nodeType == '@value':
                    if isinstance(valueType, int):
                        valueType = XSD.integer
                    if isinstance(valueType, bool):
                        valueType = XSD.boolean
                    if isinstance(valueType, float):
                        valueType = XSD.double
                    if isinstance(valueType, str):
                        valueType = XSD.string
            elif str(type) == 'https://uri.etsi.org/ngsi-ld/ListProperty':
                py_list = utils.rdf_list_to_pylist(attributes_model, hasValueList)
                # JSON, not Python repr. str([1, 2]) is '[1, 2]' and
                # str(['a']) is "['a']" -- the first disagrees with the
                # KafkaBridge's JSON.stringify ('[1,2]') so the SQLite oracle
                # and Flink compared different strings, and the second is not
                # JSON at all, so `val IS JSON ARRAY` was false and a valid
                # list of strings was reported as a datatype violation.
                # separators=(',', ':') matches JSON.stringify exactly.
                attributeValue = nullify(Literal(json.dumps(py_list, separators=(',', ':'))))
                nodeType = '@list'
            elif str(type) == 'https://uri.etsi.org/ngsi-ld/JsonProperty':
                attributeValue = nullify(hasJSON)
                nodeType = '@json'
            # observedAt is the EVENT time and now has a column of its own,
            # mirroring the payload field debeziumBridge writes. `ts` is the
            # write time on both sides, and nothing orders by it.
            # An instance without one has none, as on the platform.
            observed_at = "CAST(NULL AS STRING)"
            if observedAt is not None:
                observed_at = f"'{str(observedAt)}'"
            attribute_rows.append(
                "('" + id + "', " + parentId + ", '" + entityId.toPython() + "', '" +
                name.toPython() +
                "', '" + nodeType + "', " + valueType + ", '" + type.toPython() + "', " + attributeValue +
                ", " + str(current_dataset_id) +
                ", " + unitCode +
                ", CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), " + observed_at +
                ", CURRENT_TIMESTAMP)")
            if unitCode != 'NULL':
                attribute_rows.append(unit_code_row(id, entityId.toPython(), unitCode, observed_at))
        if attribute_rows:
            print(f'INSERT INTO `{configs.attributes_table_name}` VALUES',
                  file=sqlitef)
            print(',\n'.join(str(row) for row in sorted(attribute_rows, key=str)),
                  end='', file=sqlitef)
        print(";", file=sqlitef)

        # Create ngsild tables by sparql
        knowledge = utils.transitive_closure(knowledge)
        table_model = utils.union_graph(model, knowledge, g)
        qres = table_model.query(ngsild_tables_query_noinference)
        tables = {}

        # Now create the entity tables
        for id, type, field, tabletype in qres:
            key = utils.camelcase_to_snake_case(utils.strip_class(tabletype.toPython()))
            if key not in tables:
                table = {}

                tables[key] = table
            idstr = id.toPython()
            if idstr not in tables[key]:
                tables[key][idstr] = []
                tables[key][idstr].append(idstr)
                tables[key][idstr].append(type.toPython())
                tables[key][idstr].append('CAST(NULL as BOOLEAN)')
                tables[key][idstr].append('CURRENT_TIMESTAMP')
        # Every other entity of the model as well (#1113). The platform loads
        # every entity, whether or not a shape targets its type, and a
        # relationship's sh:class check looks the linked entity up here: an
        # entity left out was reported as not linked offline but not on Flink.
        add_untargeted_entities(model, tables)
        for type, ids in sorted(tables.items(), key=str):
            for id, table in sorted(ids.items(), key=str):
                print(f'INSERT INTO `{entity_table_name}` VALUES',
                      file=sqlitef)
                first = True
                print("(", end='', file=sqlitef)
                for field in table:
                    if first:
                        first = False
                    else:
                        print(", ", end='', file=sqlitef)
                    if isinstance(field, str) and not field ==\
                            'CURRENT_TIMESTAMP' and 'CAST(' not in field:
                        print("'" + field + "'", end='', file=sqlitef)
                    else:
                        print(field, end='', file=sqlitef)
                print(");", file=sqlitef)


if __name__ == '__main__':
    args = parse_args()
    shaclfile = args.shaclfile
    knowledgefile = args.knowledgefile
    modelfile = args.modelfile
    main(shaclfile, knowledgefile, modelfile)
