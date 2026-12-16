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
"""plan_sql.py <rendered release>... -s <statement set> -o <plan.sql>

Writes the SQL script that Flink's sql-client plans (#1236, #1271): what the
validation job runs (FlinkSqlGateway/submitjob/job.py), with every statement
as EXPLAIN instead of being executed.

The rendered releases are `helmfile template` outputs: the shacl release of an
environment and sql-core. The tables and views come from the operator's own
code (FlinkSqlServicesOperator/tables_and_views.py), in the order the operator
sends them; the settings and statements from the statement set and its
ConfigMaps.

The script holds, in order:
- the functions of SPARQL_ENGINE=ladder, as job.py registers them;
- the statement set's settings, with pipeline.name first, as the operator
  sends them;
- the tables and the views the statement set names;
- each statement as `EXPLAIN <statement>;`, so the first one Flink can't plan
  is named, then all of them as one `EXPLAIN STATEMENT SET`, planned
  together, as the job is.
"""

import argparse
import importlib.util
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
OPERATOR = os.path.join(HERE, '..', '..', '..', '..', 'FlinkSqlServicesOperator')

# FlinkSqlGateway/submitjob/job.py registers these for SPARQL_ENGINE=ladder.
LADDER_FUNCTIONS = ('Route', 'Step', 'Match', 'Value', 'Text', 'Group')


def _tables_and_views():
    spec = importlib.util.spec_from_file_location(
        'tables_and_views', os.path.join(OPERATOR, 'tables_and_views.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Resource:
    """A rendered resource as the operator reads it: metadata.name and
    metadata.namespace as attributes, spec as a dict."""

    class Metadata:
        def __init__(self, metadata):
            self.name = metadata.get('name')
            self.namespace = metadata.get('namespace', 'iff')

    def __init__(self, document):
        self.metadata = Resource.Metadata(document.get('metadata') or {})
        self.spec = document.get('spec') or {}
        self.data = document.get('data') or {}


class Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)

    def debug(self, message):
        pass

    info = debug
    error = warning


def load(paths):
    """The resources of the rendered releases, by kind and name."""
    resources = {}
    for path in paths:
        with open(path) as handle:
            for document in yaml.safe_load_all(handle):
                if document and document.get('kind'):
                    name = (document.get('metadata') or {}).get('name')
                    resources.setdefault(document['kind'], {})[name] = Resource(document)
    return resources


def _quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def _statement(sql, what):
    """sql as one statement of a sql-client script, ending in ';'. sql-client
    -f ends a statement at a ';' that ends a line, in a comment too (the gateway
    hands each statement over whole), so full-line comments are dropped, and
    any other line ending in ';' is refused."""
    lines = [line for line in sql.split('\n') if not line.strip().startswith('--')]
    body = '\n'.join(lines).rstrip('; \t\n')
    for line in body.split('\n'):
        if line.rstrip().endswith(';'):
            raise SystemExit(f'{what}: a line ends in ";" inside the statement, which sql-client -f '
                             f'would split there: {line.strip()}')
    return body


# The names Flink 1.20 loads for state.backend (StateBackendLoader): a free
# string that SET and EXPLAIN take as it is, which the job only reads when it
# starts on the cluster (#1271).
STATE_BACKENDS = ('hashmap', 'rocksdb')
STATE_BACKEND_KEYS = ('state.backend', 'state.backend.type')


def check_setting(key, value):
    """Refuses what Flink would only refuse once the job starts."""
    if '{{' in str(value):
        raise SystemExit(f'the setting {key} is not rendered: {value}')
    if key in STATE_BACKEND_KEYS and str(value) not in STATE_BACKENDS:
        raise SystemExit(f'the setting {key} names the state backend {value}, which Flink does not know '
                         f'(one of: {", ".join(STATE_BACKENDS)})')


def plan_statements(resources, statementset_name):
    """The statements of the plan script for the statement set of that name,
    as (label, sql) in order, each sql without its final ';'."""
    tables_and_views = _tables_and_views()
    logger = Logger()
    try:
        statementset = resources['BeamSqlStatementSet'][statementset_name]
    except KeyError:
        raise SystemExit(f'no BeamSqlStatementSet {statementset_name} in the rendered releases')
    spec = statementset.spec
    result = []
    for function in LADDER_FUNCTIONS:
        result.append((f'the function sparql_{function.lower()}',
                       f'CREATE TEMPORARY SYSTEM FUNCTION sparql_{function.lower()} '
                       f"AS 'org.industryfusion.sparql.Functions${function}' LANGUAGE JAVA"))
    namespace = statementset.metadata.namespace
    settings = [{'pipeline.name': f'{namespace}/{spec.get("name") or statementset.metadata.name}'}]
    settings += spec.get('sqlsettings') or []
    for setting in settings:
        for key, value in setting.items():
            check_setting(key, value)
            result.append((f'the setting {key}', f'SET {_quote(key)} = {_quote(value)}'))
    for name in spec.get('tables') or []:
        table = resources.get('BeamSqlTable', {}).get(name)
        if table is None:
            raise SystemExit(f'the statement set names the table {name}, which no release renders')
        ddl = tables_and_views.create_ddl_from_beamsqltables(table, logger)
        if ddl is None:
            raise SystemExit(f'the table {name}: ' + '; '.join(logger.warnings))
        result.append((f'the table {name}', _statement(ddl, f'the table {name}')))
    for name in spec.get('views') or []:
        view = resources.get('BeamSqlView', {}).get(name)
        if view is None:
            raise SystemExit(f'the statement set names the view {name}, which no release renders')
        result.append((f'the view {name}', _statement(tables_and_views.create_view(view), f'the view {name}')))
    statements = [(f'statement {number}', statement)
                  for number, statement in enumerate(spec.get('sqlstatements') or [])]
    for reference in spec.get('sqlstatementmaps') or []:
        name = reference.split('/')[-1]
        configmap = resources.get('ConfigMap', {}).get(name)
        if configmap is None:
            raise SystemExit(f'the statement set names the ConfigMap {name}, which no release renders')
        statements += [(f'statement {key} of the ConfigMap {name}', statement)
                       for key, statement in configmap.data.items()]
    if not statements:
        raise SystemExit(f'the statement set {statementset_name} holds no statement')
    statements = [(label, _statement(sql, label)) for label, sql in statements]
    result += [(label, f'EXPLAIN {sql}') for label, sql in statements]
    result.append(('the statement set, planned as one job',
                   'EXPLAIN STATEMENT SET BEGIN\n' + ''.join(f'{sql};\n' for _, sql in statements) + 'END'))
    return result


def plan_script(statements):
    """The sql-client script of these statements."""
    return ''.join(f'{sql};\n' for _, sql in statements)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('releases', nargs='+', help='helmfile template outputs')
    parser.add_argument('-s', '--statementset', default='shacl-validation')
    parser.add_argument('-o', '--output', required=True,
                        help='the script; <output>.json lists its statements for run_plan.py')
    args = parser.parse_args(argv)
    statements = plan_statements(load(args.releases), args.statementset)
    with open(args.output, 'w') as handle:
        handle.write(plan_script(statements))
    with open(args.output + '.json', 'w') as handle:
        json.dump([{'label': label, 'sql': sql} for label, sql in statements], handle, indent=1)
    explains = sum(1 for _, sql in statements if sql.startswith('EXPLAIN '))
    print(f'{args.output}: {explains} plans of {args.statementset}')


if __name__ == '__main__':
    main(sys.argv[1:])
