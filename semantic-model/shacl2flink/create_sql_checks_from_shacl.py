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

import os
import sys
import lib.utils as utils
import lib.configs as configs
from lib.shacl_properties_to_sql import translate as translate_properties
import lib.shacl_properties_to_sql as properties
from lib.shacl_sparql_to_sql import translate as translate_sparql
from lib.shacl_construct_to_sql import translate as translate_construct
import lib.sparql_ladder as ladder
import lib.sparql_ladder_sql as ladder_sql
import lib.sparql_coverage as sparql_coverage
import lib.horizon as horizon
import lib.list_elements as list_elements
import lib.query_check as query_check
import lib.sparql_nodes as sparql_nodes
import lib.fast_yaml as fast_yaml
from lib.sparql_ladder_sql import translate as translate_ladder
import ruamel.yaml
import rdflib
import argparse

commonyamlfile = '../../helm/common.yaml'


def parse_args(args=sys.argv[1:]):
    parser = argparse.ArgumentParser(description='\
create_sql_checks_from_shacl.py <shacl.ttl> <knowledge.ttl>')

    parser.add_argument('shaclfile', help='Path to the SHACL file')
    parser.add_argument('knowledgefile', help='Path to the knowledge file')
    parser.add_argument('-c', '--context', help='Context URI. If not given it is derived implicitly \
from the common helmfile configs.')
    parser.add_argument('--namespace', help='namespace for configmaps', default='iff')
    parser.add_argument('-p', '--enable-checkpointing', action="store_true", default=False,
                        help="Enable checkpointing by putting checkpointing options into the flink sql yaml.")
    parser.add_argument('-d', '--disable-rocksdb', action="store_true", default=False,
                        help="Disable RocksDB state backend.")
    parser.add_argument('--sparql-engine', choices=['classic', 'ladder'], default='classic',
                        help="How SPARQL constraints and rules are compiled. classic (default): one SQL statement per \
query. ladder (ALPHA): all queries as data for one fixed set of joins.")
    parser.add_argument('--aggregate-horizon', default=None,
                        help="The default time horizon of the aggregates over attribute history, an xsd:duration \
(PT24H, P7D). A rule's ifa:horizon overrides it. Default: flink.aggregateHorizon of helm/common.yaml, else PT24H.")
    parser.add_argument('--aggregate-versions', default=None,
                        help="The most versions of one attribute instance an aggregate over history counts within \
its horizon (the newest): an integer, or auto = table.exec.mini-batch.size / 10 of the job (100). Default: \
flink.aggregateVersions of helm/common.yaml, else auto.")
    parser.add_argument('--shared-joins', action=argparse.BooleanOptionalAction, default=None,
                        help="Read the join chain of the property and the relationship checks once for every \
constraint kind (the default) or, with --no-shared-joins, once per kind as before. Also SHACL2FLINK_SHARED_JOINS=0|1.")

    parsed_args = parser.parse_args(args)
    return parsed_args


def main(shaclfile, knowledgefile, context, maps_namespace, output_folder='output', enable_checkpointing=False,
         disable_rocksdb=False, sparql_engine='classic'):
    # If no context is defined, try to derive it from common.yaml
    prefixes = {}
    if context is None:
        commonyaml = ruamel.yaml.YAML()
        try:
            with open(commonyamlfile, "r") as file:
                yaml_dict = commonyaml.load(file)
                context = yaml_dict['ontology']['baseUri'] + 'context.jsonld'
        except Exception:
            print("Could neither derive context file implicitly, nor by commandline. Check if common.yaml \
is accessible.", file=sys.stderr)
            sys.exit(1)
    try:
        context_graph = rdflib.Graph()
        context_graph.parse(context, format="json-ld")
        for prefix, namespace in context_graph.namespaces():
            prefixes[prefix] = rdflib.Namespace(namespace)
    except Exception as e:
        print(f"Could not derive prefixes from context file. Check if contextfile {context} is valid and \
accessible: {e}", file=sys.stderr)
        sys.exit(1)
    if 'base' not in prefixes.keys():
        print(f"No prefix 'base:' is found in your given context {context}. This is needed!", file=sys.stderr)
        sys.exit(1)
    utils.create_output_folder(output_folder)

    # The ConfigMaps hold megabytes of SQL: the same YAML, written faster.
    yaml = fast_yaml.yaml_dumper()

    # Parsed once for the two translations that read it with rdflib.
    knowledge = rdflib.Graph()
    knowledge.parse(knowledgefile)
    # The graph both of them build, the shapes with the knowledge's triples,
    # built once: the rules (only read) first, then the properties, which
    # change it.
    shapes = rdflib.Graph()
    shapes.parse(shaclfile)
    # sh:class on list elements is not checked yet (#1453): said, not passed silently (#1210)
    list_elements.warn(shapes)
    # read while the graph holds the shapes as they are written, and said with the errors below
    uncompiled = [(one, query_check.left_out(one, utils.shape_key(shapes, one.shape), [shaclfile]))
                  for one in sparql_nodes.left_out(shapes, knowledge)]
    shapes += knowledge
    errors = []
    problems = []
    ladder_rows = ''
    coverage = ladder.Coverage()
    if sparql_engine == 'ladder':
        # ALPHA. A shape it refuses is compiled by the classic method, as a
        # whole, and named (sparql_coverage); a query neither compiles stops
        # the build.
        sqlite2, (statementsets2, tables2, views2) = '', ([], [], [])
        sqlite3, (statementsets3, tables3, views3) = '', ([], [], [])
        try:
            sqlite3, (statementsets3, tables3, views3), ladder_rows = \
                translate_ladder(shaclfile, knowledgefile, knowledge, prefixes, coverage)
        except utils.UnsupportedShape as unsupported:
            errors.append(str(unsupported))
        except utils.UnsupportedQueries as unsupported:
            problems += unsupported.problems
        fallback = set(coverage.refused)
        compiled = {}
        if fallback:
            # the rules before the properties, which change the shapes graph
            try:
                sqlite2, (statementsets2, tables2, views2) = \
                    translate_construct(shaclfile, knowledge, shapes, only=fallback, compiled=compiled)
            except utils.UnsupportedQueries as unsupported:
                problems += unsupported.problems
            try:
                sqlite4, (statementsets4, tables4, views4) = \
                    translate_sparql(shaclfile, knowledgefile, prefixes, only=fallback, compiled=compiled)
                sqlite2, statementsets2 = sqlite4 + sqlite2, statementsets4 + statementsets2
                tables2, views2 = tables4 + tables2, views4 + views2
            except utils.UnsupportedQueries as unsupported:
                problems += unsupported.problems
        if not errors and not problems:
            errors += sparql_coverage.dropped(coverage.queries, fallback, compiled)
    else:
        # read before the properties change the shapes graph
        coverage.queries = sparql_coverage.count_queries(shapes, prefixes)
        try:
            sqlite3, (statementsets3, tables3, views3) = \
                translate_construct(shaclfile, knowledge, shapes)
        except utils.UnsupportedQueries as unsupported:
            problems += unsupported.problems

    try:
        sqlite, (statementsets, tables, views, constraints, postgres_constraints) = \
            translate_properties(shaclfile, knowledge, prefixes, shapes)
    except utils.UnsupportedShape as unsupported:
        # A build error, not a crash: print it plainly and stop. Compiling the
        # rest would produce a deployable pipeline that quietly validates less
        # than the shapes say it does.
        errors.append(str(unsupported))

    if sparql_engine != 'ladder':
        try:
            sqlite2, (statementsets2, tables2, views2) = \
                translate_sparql(shaclfile, knowledgefile, prefixes)
        except utils.UnsupportedQueries as unsupported:
            problems += unsupported.problems

    # What nothing reads, unless one of the errors names it already. One text of
    # `errors` lists several shapes, a line each: compared line by line.
    said = [line for error in errors for line in error.splitlines()] + [str(problem) for problem in problems]
    problems += [problem for one, problem in uncompiled if not sparql_nodes.is_named(one, said)]

    # Everything that stands in the way, at once: fixing one error to be shown
    # the next takes a build each.
    if errors or problems:
        for error in errors:
            print(f'ERROR: {error}', file=sys.stderr)
        if problems:
            print(f'ERROR: {len(problems)} SPARQL expression(s) cannot be compiled to Flink SQL.', file=sys.stderr)
            for number, problem in enumerate(problems, 1):
                print(f'\n{number}) {problem}', file=sys.stderr)
        sys.exit(1)

    report = sparql_coverage.report(sparql_engine, coverage.queries, coverage.refused)
    for line in sparql_coverage.lines(report):
        print(line, file=sys.stderr)

    # sorted, not just deduplicated: set iteration order varies per process, so
    # an unsorted list here reshuffles the tables/views of every generated
    # statement set from one build to the next
    tables = sorted(set(tables2).union(set(tables)).union(set(tables3)))
    views = sorted(set(views2).union(set(views)).union(set(views3)))

    split_statementsets = utils.split_statementsets(statementsets + statementsets2 + statementsets3,
                                                    configs.max_sql_configmap_size)
    split_constraints = utils.split_statementsets(constraints,
                                                  configs.max_sql_configmap_size)
    with open(os.path.join(output_folder, "shacl-validation.yaml"), "w") as f, \
            open(os.path.join(output_folder, "shacl-validation-maps.yaml"), "w") as fm:

        num = 0
        statementmap = []
        for statementset_map in split_statementsets:
            num += 1
            fm.write("---\n")
            configmapname = 'shacl-validation-configmap' + str(num)
            yaml.dump(utils.create_configmap(configmapname, statementset_map), fm)
            statementmap.append(f'{maps_namespace}/{configmapname}')
        # The chart picks the state backend at deploy time: rocksdb by
        # default, hashmap with the highthroughput profile (helm/README.md).
        # The validation's parallelism is a value of its own for that profile.
        utils.dump_statementmap(utils.create_statementmap(
            'shacl-validation', tables, views, statementmap, enable_checkpointing,
            use_rocksdb=(not disable_rocksdb), backend_from_values=True,
            parallelism="{{ .Values.flink.validationParallelism }}"), f)

    with open(os.path.join(output_folder, "shacl-validation.sqlite"), "w") as sqlitef, \
            open(os.path.join(output_folder, "shacl-constraints.postgres"), "w") as postgresf:
        print(sqlite + sqlite2 + sqlite3, file=sqlitef)
        print(postgres_constraints, file=postgresf)
        if ladder_rows:
            print(ladder_rows, file=postgresf)
    # the deploy names the shapes on classic from it (validation_job.sh, sparql_fallback)
    sparql_coverage.write(output_folder, report)
    # the e2e test compares it with the running job's plan
    with open(os.path.join(output_folder, "shared-join-statements.txt"), "w") as sharedf:
        print(properties.SHARED_STATEMENTS, file=sharedf)
    if ladder_rows:
        # the deploy test compares it with the running job's plan
        with open(os.path.join(output_folder, "sparql-ladder-joins.txt"), "w") as joinsf:
            print(ladder_sql.joins, file=joinsf)

    with open(os.path.join(output_folder, "shacl-constraints.yaml"), "w") as f, \
            open(os.path.join(output_folder, "shacl-constraints-maps.yaml"), "w") as fm:

        num = 0
        statementmap = []
        for statementset_map in split_constraints:
            num += 1
            fm.write("---\n")
            configmapname = 'shacl-constraints-configmap' + str(num)
            yaml.dump(utils.create_configmap(configmapname, statementset_map), fm)
            statementmap.append(f'{maps_namespace}/{configmapname}')
        yaml.dump(utils.create_statementmap('shacl-constraints', tables, views,
                                            statementmap, enable_checkpointing=False, use_rocksdb=False), f)


def apply_shared_joins(args):
    """--shared-joins / --no-shared-joins override SHACL2FLINK_SHARED_JOINS; without either the default stays."""
    if args.shared_joins is not None:
        properties.SHARED_JOINS = args.shared_joins


if __name__ == '__main__':
    args = parse_args()
    shaclfile = args.shaclfile
    knowledgefile = args.knowledgefile
    context = args.context
    maps_namespace = args.namespace
    apply_shared_joins(args)
    try:
        if args.aggregate_horizon is not None:
            horizon.set_default(args.aggregate_horizon)
        if args.aggregate_versions is not None:
            horizon.set_versions(args.aggregate_versions)
        horizon.check()
    except horizon.HorizonError as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
    main(shaclfile, knowledgefile, context, maps_namespace, enable_checkpointing=args.enable_checkpointing,
         disable_rocksdb=args.disable_rocksdb, sparql_engine=args.sparql_engine)
    horizon.warn()
