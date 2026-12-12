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
"""run_query.py <scenario.json> [--image IMAGE] [--workdir DIR]

Runs one SPARQL constraint, as the classic engine compiles it, in a Flink
cluster (in the image of FlinkSqlGateway/Dockerfile's stage plan) over a fixed
scenario, and checks that Flink's answer is the scenario's expected one and
the SQLite checks' answer on the same rows (#1257).

Planning a statement is not running it: a correlated outer join inside a NOT
EXISTS planned, and Flink retracted every violation it found. The scenario
reads its tables from CSV files, so the sources end and the changelog of the
streaming query settles; its net result is what the job would keep.

The scenario names the shapes and the knowledge, the shape by the end of its
IRI, the entities with their type and IRI-valued properties, and the entities
expected to violate it:

    {"shacl": "../../kms/example/shacl.ttl", "knowledge": "...",
     "shape": "StateValueShape",
     "entities": [{"id": "urn:filter:1", "type": "<IRI>", "properties": {"<IRI>": "<IRI>"}}],
     "violations": ["urn:filter:1"]}

Paths are relative to the scenario file.
"""

import argparse
import csv
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

import rdflib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import lib.utils as utils  # noqa: E402
from lib.sparql_to_sql import translate_sparql  # noqa: E402

ANSI = re.compile(r'\x1b\[[0-9;]*m')
ROW = re.compile(r'^\|\s*([+-][IDU])\s*\|\s*(.*?)\s*\|\s*$', re.M)
PROPERTY = 'https://uri.etsi.org/ngsi-ld/Property'
COLUMNS = {
    'rdf': ['subject', 'predicate', '`object`'],
    'entities_view': ['id', '`type`', '`deleted`'],
    'attributes_view': ['id', 'entityId', 'name', '`type`', 'attributeValue', 'nodeType', '`deleted`', 'parentId'],
}
BOOLEANS = ('`deleted`',)
# Starts the cluster of the image and runs the script in it: sql-client alone
# plans, but a query needs a cluster.
RUN = '''#!/bin/bash
/opt/flink/bin/start-cluster.sh > /dev/null 2>&1
for i in $(seq 60); do curl -sf localhost:8081/overview > /dev/null 2>&1 && break; sleep 1; done
exec /opt/flink/bin/sql-client.sh -f /query/query.sql
'''


def load(path):
    with open(path) as handle:
        scenario = json.load(handle)
    base = os.path.dirname(os.path.abspath(path))
    for key in ('shacl', 'knowledge'):
        scenario[key] = os.path.join(base, scenario[key])
    return scenario


def compile_query(scenario):
    """The classic SQL of the scenario's shape, and the knowledge as it is loaded (transitively closed)."""
    shapes = rdflib.Graph().parse(scenario['shacl'])
    knowledge = utils.load_graph(scenario['shacl'], scenario['knowledge'])
    found = [s for s in shapes.subjects(rdflib.SH.sparql, None) if str(s).endswith('/' + scenario['shape'])]
    if len(found) != 1:
        raise SystemExit(f'{scenario["shape"]}: {len(found)} sh:sparql shapes end with that name')
    constraint = next(shapes.objects(found[0], rdflib.SH.sparql))
    query = str(next(shapes.objects(constraint, rdflib.SH.select)))
    target = next(shapes.objects(found[0], rdflib.SH.targetClass))
    closed = utils.transitive_closure(knowledge)
    sql, _ = translate_sparql(None, None, query, target, closed)
    return sql, closed


def rows(scenario, closed):
    """The rows of the tables the query reads: the knowledge's IRI triples and the scenario's entities."""
    rdf = sorted({(f'<{s}>', f'<{p}>', f'<{o}>') for s, p, o in closed
                  if isinstance(s, rdflib.URIRef) and isinstance(o, rdflib.URIRef)})
    entities = [(e['id'], e['type'], None) for e in scenario['entities']]
    attributes = [(f'{e["id"]}\\{name}', e['id'], name, PROPERTY, value, '@id', None, None)
                  for e in scenario['entities'] for name, value in sorted(e.get('properties', {}).items())]
    return {'rdf': rdf, 'entities_view': entities, 'attributes_view': attributes}


def in_sqlite(sql, tables):
    """The entities the SQLite checks report."""
    database = sqlite3.connect(':memory:')
    for name, data in tables.items():
        columns = COLUMNS[name]
        database.execute(f'CREATE TABLE {name} ({", ".join(columns)})')
        database.executemany(f'INSERT INTO {name} VALUES ({", ".join("?" * len(columns))})', data)
    found = database.execute(f'SELECT DISTINCT `this` FROM ({utils.process_sql_dialect(sql, True)})').fetchall()
    return sorted(row[0] for row in found)


def script(sql, tables, workdir):
    """Writes the CSV files and the sql-client script of the Flink run into workdir."""
    for name, data in tables.items():
        os.makedirs(os.path.join(workdir, name), exist_ok=True)
        with open(os.path.join(workdir, name, 'data.csv'), 'w', newline='') as handle:
            csv.writer(handle).writerows([['' if v is None else v for v in row] for row in data])
    lines = ["SET 'sql-client.execution.result-mode' = 'tableau';", "SET 'execution.runtime-mode' = 'streaming';"]
    for name in tables:
        fields = ', '.join(f'{c} {"BOOLEAN" if c in BOOLEANS else "STRING"}' for c in COLUMNS[name])
        lines.append(f"CREATE TABLE {name} ({fields}) WITH ('connector' = 'filesystem', "
                     f"'path' = '/query/{name}', 'format' = 'csv', 'csv.null-literal' = '');")
    query = ' '.join(utils.process_sql_dialect(sql, False).split()).rstrip(';')
    lines.append(f'SELECT DISTINCT `this` FROM ({query});')
    with open(os.path.join(workdir, 'query.sql'), 'w') as handle:
        handle.write('\n'.join(lines) + '\n')
    with open(os.path.join(workdir, 'run.sh'), 'w') as handle:
        handle.write(RUN)


def net(output):
    """What the changelog of sql-client's tableau output keeps, one column per row."""
    output = ANSI.sub('', output)
    if '[ERROR]' in output:
        raise SystemExit('Flink could not run the query:\n' + output[output.find('[ERROR]'):][:3000])
    if 'Received a total of' not in output:
        raise SystemExit('Flink gave no result:\n' + output[-3000:])
    kept = {}
    for op, value in ROW.findall(output):
        kept[value] = kept.get(value, 0) + (1 if op in ('+I', '+U') else -1)
    return sorted(value for value, count in kept.items() if count > 0)


def in_flink(workdir, image):
    command = ['docker', 'run', '--rm', '-v', f'{os.path.abspath(workdir)}:/query:ro', image,
               'bash', '/query/run.sh']
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    if result.returncode != 0:
        raise SystemExit(f'{" ".join(command)} ended with {result.returncode}:\n{result.stdout[-3000:]}')
    return net(result.stdout)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('scenario')
    parser.add_argument('--image', default='iff-flink-plan')
    parser.add_argument('--workdir', help='where the files of the run go (default: a temporary directory)')
    args = parser.parse_args(argv)
    scenario = load(args.scenario)
    sql, closed = compile_query(scenario)
    tables = rows(scenario, closed)
    expected = sorted(scenario['violations'])
    sqlite = in_sqlite(sql, tables)
    if sqlite != expected:
        raise SystemExit(f'{args.scenario}: SQLite reports {sqlite}, the scenario expects {expected}')
    with tempfile.TemporaryDirectory() as temporary:
        workdir = args.workdir or temporary
        os.makedirs(workdir, exist_ok=True)
        script(sql, tables, workdir)
        flink = in_flink(workdir, args.image)
    if flink != expected:
        raise SystemExit(f'{args.scenario}: Flink keeps {flink}, SQLite and the scenario {expected}')
    print(f'{args.scenario}: Flink and SQLite report {expected}')


if __name__ == '__main__':  # pragma: no cover
    main(sys.argv[1:])
