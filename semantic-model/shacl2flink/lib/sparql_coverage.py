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
"""
The share of a build's SPARQL constraints and rules that SPARQL_ENGINE=ladder
(alpha) compiles (openspec shacl2flink/sparql-compilation, "The ladder's
coverage is reported"). Every build writes it into output/sparql-coverage.json;
a build with the ladder also prints it. The deploy names the shapes that run
on classic from that file (validation_job.sh, sparql_fallback).
"""
import json
import os

import lib.utils as utils
from lib.shacl_construct_to_sql import sparql_get_all_rule_nodes
from lib.shacl_sparql_to_sql import sparql_get_all_sparql_nodes

FILE = 'sparql-coverage.json'


def count_queries(graph, prefixes):
    """{shape: the number of its SPARQL constraints and rules}, as the ladder counts them (sparql_ladder.Coverage)."""
    queries = {}
    for query in (sparql_get_all_sparql_nodes, sparql_get_all_rule_nodes):
        for row in graph.query(query, initNs=prefixes):
            shape = utils.shape_key(graph, row.nodeshape)
            queries[shape] = queries.get(shape, 0) + 1
    return queries


def dropped(queries, refused, compiled):
    """
    The shapes that fall back to classic and that classic did not compile completely, one text each: the build
    stops on them, as a query neither method compiles may never pass for one that runs on classic.

    Args:
        queries: {shape: the number of its queries}, as the ladder counted them
        refused: the shapes that fall back
        compiled: {shape: the number of its queries classic compiled}
    """
    return [f'The shape {shape} falls back to classic, which compiled {compiled.get(shape, 0)} of '
            f'{queries.get(shape, 0)} of its SPARQL constraints and rules. This is an error of shacl2flink; build '
            'with SPARQL_ENGINE=classic.'
            for shape in sorted(refused) if compiled.get(shape, 0) != queries.get(shape, 0)]


def report(engine, queries, refused):
    """
    Args:
        engine: classic or ladder
        queries: {shape: the number of its queries}
        refused: {shape: [reasons]} of the shapes that fall back to classic
    """
    every = sum(queries.values())
    if engine != 'ladder':
        return {'engine': engine, 'queries': {'ladder': 0, 'all': every}, 'shapes': {'ladder': 0, 'all': len(queries)},
                'fallback': []}
    fallback = [{'shape': shape, 'queries': queries.get(shape, 0), 'reasons': refused[shape]}
                for shape in sorted(refused)]
    return {'engine': engine,
            'queries': {'ladder': every - sum(entry['queries'] for entry in fallback), 'all': every},
            'shapes': {'ladder': len(queries) - len(fallback), 'all': len(queries)},
            'fallback': fallback}


def percent(part, whole):
    # rounded down: 199 of 200 is not 100 %
    return part * 100 // whole if whole else 100


def lines(data):
    """What a build with the ladder prints: the coverage, then a line per shape on classic."""
    if data['engine'] != 'ladder' or not data['queries']['all']:
        return []
    queries, shapes = data['queries'], data['shapes']
    said = [f"SPARQL_ENGINE=ladder: {queries['ladder']} of {queries['all']} queries "
            f"({percent(queries['ladder'], queries['all'])} %), {shapes['ladder']} of {shapes['all']} shapes"]
    for entry in data['fallback']:
        reasons = '; '.join(reason.splitlines()[0] for reason in entry['reasons'])
        said.append(f"SPARQL_ENGINE=ladder: the shape {entry['shape']} runs on classic, the ladder does not "
                    f"support {reasons}")
    return said


def write(output_folder, data):
    with open(os.path.join(output_folder, FILE), 'w') as handle:
        json.dump(data, handle, indent=1, sort_keys=True)
        handle.write('\n')
