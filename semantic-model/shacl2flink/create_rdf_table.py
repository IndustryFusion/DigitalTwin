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

import argparse
import os.path
import sys
import math
import hashlib
import ruamel.yaml
import rdflib
from lib import utils
from lib import configs


filter_out = """
PREFIX iff: <https://industry-fusion.com/types/v0.9/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
PREFIX sh: <http://www.w3.org/ns/shacl#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>

CONSTRUCT {?s ?p ?o}
where {
    ?s ?p ?o .
    FILTER((?o = rdfs:Class || ?p = rdfs:subClassOf)
    && ?o != rdfs:Resource
    && ?o != rdfs:Thing
    && ?o != owl:Thing
    && ?o != owl:Class)
}
"""
golang_function = """
{{- $canLookup := not (empty (lookup "v1" "Namespace" "" "kube-system")) -}}
{{- $password := "PLACEHOLDER" -}}
{{- $secName := trim (required "Set .Values.flink.db.replicationUserSecret" .Values.flink.db.replicationUserSecret) -}}
{{- $sec := lookup "v1" "Secret" .Release.Namespace $secName -}}
{{- if and $canLookup (not $sec) -}}
  {{- fail (printf "Secret %q not found in %s" $secName .Release.Namespace) -}}
{{- end -}}
{{- if $canLookup -}}
  {{- $password := b64dec (get $sec.data "password") -}}
{{- end }}
"""

grant_reader_access = """
ALTER DEFAULT PRIVILEGES FOR ROLE {{ flink_writer_user }} IN SCHEMA public
  GRANT SELECT ON TABLES TO {{ flink_reader_user }};
ALTER DEFAULT PRIVILEGES FOR ROLE {{ flink_writer_user }} IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO {{ flink_reader_user }};
"""


def parse_args(args=sys.argv[1:]):
    parser = argparse.ArgumentParser(description='create_rdf_table.py --namespace <ns>\
                                                  <knowledge.ttl>')
    parser.add_argument('knowledgefile', help='Path to the knowledge file')
    parser.add_argument('--namespace', help='namespace for configmaps', default='iff')
    parser.add_argument('-c', '--create-yaml-statementsets', action="store_true", default=False,
                        help="Create YAML statement sets (default is to use Postgres).")
    parser.add_argument('-t', '--create-kafka-topic', action="store_true", default=False,
                        help="Create Kafka topic.")
    parsed_args = parser.parse_args(args)
    return parsed_args


def create_table(sqldialect=utils.SQL_DIALECT.SQL):
    table = []
    if sqldialect in [utils.SQL_DIALECT.SQL, utils.SQL_DIALECT.SQLITE]:
        table.append({"subject": "STRING"})
        table.append({"predicate": "STRING"})
        table.append({"object": "STRING"})
        table.append({"index": "INTEGER"})
    elif sqldialect == utils.SQL_DIALECT.POSTGRES:
        table.append({"subject": "TEXT"})
        table.append({"predicate": "TEXT"})
        table.append({"object": "TEXT"})
        table.append({"index": "INTEGER"})
    return table


def create_statementset(graph):
    """
    """
    max_per_set = configs.rdf_max_per_set
    num_sets = math.ceil(len(graph) / max_per_set)
    # The rows of each set, joined at the end: appending to a string held in a
    # list copies it every time, quadratic in the size of a set.
    rows = [[] for _ in range(num_sets)]
    hash_counter = {}
    num = 0
    for s, p, o in utils.in_stable_order(graph.triples((None, None, None))):
        if isinstance(s, rdflib.Literal):
            continue
        index = math.floor(num / max_per_set)
        hash_object = hashlib.sha256(f'{s}{p}'.encode('utf-8'))
        hex_dig = hash_object.hexdigest()
        if hex_dig not in hash_counter:
            hash_counter[hex_dig] = 0
        else:
            hash_counter[hex_dig] += 1
        rows[index].append("(" + utils.format_node_type(s) + ", " + utils.format_node_type(p) +
                           ", " + utils.format_node_type(o) + ", " + str(hash_counter[hex_dig]) + ")")
        num += 1
    statementsets = [",\n".join(set_rows) for set_rows in rows]
    for num in range(num_sets):
        if statementsets[num] != '':
            statementsets[num] += ";"
        else:
            # Why is this needed? Looks like RDFS-Closure creates Literal subjects
            # which are filtered out by the continue above. This can lead to mismatch between
            # calculated sets and real-sets.
            del statementsets[num]
    return statementsets


def main(knowledgefile, namespace, output_folder='output', create_yaml_statementsets=False, create_kafka_topic=False):
    yaml = ruamel.yaml.YAML()

    utils.create_output_folder(output_folder)

    # Create RDF table object
    table_name = configs.rdf_table_obj_name
    spec_name = configs.rdf_table_name
    table = create_table()
    primary_key = ['subject', 'predicate', 'index']

    # Create RDF statements to insert data
    g = utils.load_graph(knowledgefile)
    g = utils.transitive_closure(g)
    g = utils.with_canonical_blank_nodes(g)
    statementsets = create_statementset(g)
    sqlitestatements = ''
    common_data = utils.get_common_data()
    postgresstatements = ''
    postgress_repl_access = grant_reader_access.replace("{{ flink_writer_user }}",
                                                        common_data['flink']['db']['writeUser']) \
        .replace("{{ flink_reader_user }}", common_data['flink']['db']['replicationUser']) + '\n'
    for statementset in statementsets:
        sqlitestatements += f'INSERT OR REPLACE INTO `{spec_name}` VALUES\n' + \
            statementset
        postgresstatements += f'INSERT INTO "{spec_name}" VALUES\n' + \
            statementset
    sqlstatementsets = list(map(lambda statementset: f'INSERT INTO `{spec_name}` VALUES\n' +
                            statementset, statementsets))

    # Kafka topic object for RDF
    config = {}
    config['retention.ms'] = configs.rdf_retention_ms

    # populate sqlite file
    with open(os.path.join(output_folder, "rdf.sqlite"), "w") as fp:
        fp.write(utils.create_sql_table(spec_name, table, primary_key))
        fp.write('\n')
        fp.write(sqlitestatements)

    # populate postgres file
    with open(os.path.join(output_folder, "rdf.postgres"), "w") as fp:
        postgres_table = create_table(utils.SQL_DIALECT.POSTGRES)
        fp.write(postgress_repl_access)
        fp.write('\n')
        fp.write(utils.create_sql_table(spec_name, postgres_table, primary_key, dialect=utils.SQL_DIALECT.POSTGRES))
        fp.write('\n')
        fp.write(postgresstatements)

    with open(os.path.join(output_folder, "rdf.yaml"), "w") as fp, \
            open(os.path.join(output_folder, "rdf-kafka.yaml"), "w") as fk, \
            open(os.path.join(output_folder, "rdf-maps.yaml"), "w") as fm:

        num = 0
        statementmap = []
        if create_yaml_statementsets:
            for statementset in sqlstatementsets:
                num += 1
                fm.write("---\n")
                configmapname = 'rdf-configmap' + str(num)
                yaml.dump(utils.create_configmap(configmapname, [statementset], {'shacl-data': 'rdf-configmap'}), fm)
                statementmap.append(f'{namespace}/{configmapname}')
            fp.write("---\n")
            yaml.dump(utils.create_statementmap('rdf-statements', [table_name],
                                                [], statementmap, use_rocksdb=False), fp)
        if create_kafka_topic:
            fk.write("---\n")
            yaml.dump(utils.create_kafka_topic(utils.class_to_obj_name(configs.rdf_topic),
                                               configs.rdf_topic,
                                               configs.kafka_topic_object_label,
                                               config), fk)
        fp.write('---\n')
        value = {'format': 'json',
                 'json.fail-on-missing-field': False,
                 'json.ignore-parse-errors': True}
        connector = 'upsert-kafka'
        kafka = {
            'topic': configs.rdf_topic,
            'properties': {
                'bootstrap.servers': configs.kafka_bootstrap
            },
            'key.format': 'json'
        }
        yaml.dump(utils.create_yaml_table(table_name, connector, table,
                  primary_key, kafka, value), fp)


if __name__ == '__main__':
    args = parse_args()
    knowledgefile = args.knowledgefile
    namespace = args.namespace
    cys = args.create_yaml_statementsets
    ckt = args.create_kafka_topic
    main(knowledgefile, namespace, create_yaml_statementsets=cys, create_kafka_topic=ckt)
