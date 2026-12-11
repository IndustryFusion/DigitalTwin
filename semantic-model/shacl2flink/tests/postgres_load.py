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
Load a build's Postgres files into a real Postgres, as the deploy does (#1364).

    python3 tests/postgres_load.py <database> <folder>

<database> is created anew; the server comes from the PG* environment (PGHOST, PGPORT,
PGUSER, PGPASSWORD) and is reached with psql. The files of <folder> are loaded in the deploy's
order (Makefile, submit-postgres-tables): rdf.postgres, ngsild.postgres,
shacl-constraints.postgres. Any SQL error stops the load and fails with Postgres' message. Then
every table a file inserts into must hold as many rows as the file inserts.

A failed INSERT does not stop the platform: the table stays empty and the validation joins
every check against nothing, without an error anywhere in the job (#1176). SQLite takes any
type in any column, so only a real Postgres shows it.
"""

import re
import subprocess
import sys

FILES = ['rdf.postgres', 'ngsild.postgres', 'shacl-constraints.postgres']
# The deploy's roles: the files grant between them (ALTER DEFAULT PRIVILEGES).
ROLES = ['flink_writer_user', 'flink_repl_user']
INSERT = re.compile(r'INSERT INTO "?(\w+)"? VALUES')


class LoadError(Exception):
    pass


def psql(database, *args, script=None):
    result = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', database, *args],
                            input=script, capture_output=True, text=True)
    if result.returncode != 0:
        raise LoadError(result.stderr.strip() or result.stdout.strip())
    return result.stdout


def count_rows(values):
    """The number of rows in the text after VALUES: the parentheses at depth 1"""
    rows, depth, quoted = 0, 0, False
    for character in values:
        if quoted:
            quoted = character != "'"
        elif character == "'":
            quoted = True
        elif character == '(':
            depth += 1
            rows += depth == 1
        elif character == ')':
            depth -= 1
        elif character == ';' and depth == 0:
            break
    return rows


def expected_rows(sql):
    """{table: rows} the INSERTs of a script add"""
    rows = {}
    for match in INSERT.finditer(sql):
        rows[match.group(1)] = rows.get(match.group(1), 0) + count_rows(sql[match.end():])
    return rows


def create_database(database):
    psql('postgres', script=f'DROP DATABASE IF EXISTS "{database}";\nCREATE DATABASE "{database}";\n')
    for role in ROLES:
        psql('postgres', script=f"DO $$ BEGIN CREATE ROLE {role}; "
                                "EXCEPTION WHEN duplicate_object THEN NULL; END $$;\n")


def load(database, folder):
    """{table: rows} after loading the folder's files; LoadError on an SQL error or a missing row"""
    create_database(database)
    expected = {}
    for name in FILES:
        path = f'{folder}/{name}'
        with open(path) as f:
            sql = f.read()
        try:
            psql(database, '-f', path)
        except LoadError as error:
            raise LoadError(f'{name}: {error}') from None
        for table, rows in expected_rows(sql).items():
            expected[table] = expected.get(table, 0) + rows
    loaded = {}
    for table, rows in sorted(expected.items()):
        loaded[table] = int(psql(database, '-t', '-A', '-c', f'SELECT count(*) FROM "{table}"').strip())
        if loaded[table] != rows:
            raise LoadError(f'{table}: {loaded[table]} rows in Postgres, {rows} in the files')
    return loaded


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().split('\n\n')[1], file=sys.stderr)
        return 2
    try:
        loaded = load(argv[1], argv[2])
    except LoadError as error:
        print(f'ERROR: Postgres refused the files of {argv[2]}:\n{error}', file=sys.stderr)
        return 1
    for table, rows in loaded.items():
        print(f'{argv[1]}: {table} {rows} rows')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
