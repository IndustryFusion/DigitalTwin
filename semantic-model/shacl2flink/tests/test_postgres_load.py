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
tests/postgres_load.py, the load of a build's Postgres files into a real Postgres (#1364).

The tests that load need a server: the PG* environment names it (the Build workflow starts one
and sets POSTGRES_LOAD_REQUIRED, so that a missing server fails there instead of skipping).
"""

import os
import uuid

import pytest

from tests import postgres_load

RDF = """ALTER DEFAULT PRIVILEGES FOR ROLE flink_writer_user IN SCHEMA public
  GRANT SELECT ON TABLES TO flink_repl_user;
DROP TABLE IF EXISTS "rdf";
CREATE TABLE "rdf" ("subject" TEXT, "predicate" TEXT, "object" TEXT, "index" BIGINT,
PRIMARY KEY("subject","predicate","index"));
INSERT INTO "rdf" VALUES
('<a>', '<b>', 'x (y), ''z''', 0),
('<c>', '<d>', '(', 0);
"""
NGSILD = '''DROP TABLE IF EXISTS "constraint_table";
CREATE TABLE "constraint_table" ("id" TEXT, "scopeConstraintId" BIGINT, PRIMARY KEY("id"));
'''
CONSTRAINTS = 'INSERT INTO constraint_table VALUES({}, {});\n'

needs_postgres = pytest.mark.skipif(
    not os.environ.get('PGHOST') and not os.environ.get('POSTGRES_LOAD_REQUIRED'),
    reason='no Postgres: set PGHOST (and PGPORT, PGUSER, PGPASSWORD)')


def write(folder, constraints, rdf=RDF):
    (folder / 'rdf.postgres').write_text(rdf)
    (folder / 'ngsild.postgres').write_text(NGSILD)
    (folder / 'shacl-constraints.postgres').write_text(constraints)
    return str(folder)


@pytest.fixture
def database():
    name = 'test_' + uuid.uuid4().hex[:12]
    yield name
    postgres_load.psql('postgres', script=f'DROP DATABASE IF EXISTS "{name}";\n')


def test_rows_are_counted_at_the_top_level_only():
    assert postgres_load.count_rows("\n('a', 'x (y), ''z''', 0),\n('(', ')', CAST (NULL as TEXT));") == 2
    assert postgres_load.count_rows("('a');\nINSERT INTO t VALUES ('b');") == 1


def test_the_rows_of_every_insert_add_up_per_table():
    sql = RDF + CONSTRAINTS.format("'a'", 1) + 'INSERT INTO "rdf" VALUES (\'<e>\', \'<f>\', \'g\', 1);\n'
    assert postgres_load.expected_rows(sql) == {'rdf': 3, 'constraint_table': 1}


def test_without_arguments_it_prints_its_usage(capsys):
    assert postgres_load.main(['postgres_load.py']) == 2
    assert 'postgres_load.py <database> <folder>' in capsys.readouterr().err


@needs_postgres
def test_the_files_load_and_every_row_arrives(tmp_path, database, capsys):
    folder = write(tmp_path, CONSTRAINTS.format("'a'", 'CAST (NULL as BIGINT)'))
    assert postgres_load.main(['postgres_load.py', database, folder]) == 0
    assert capsys.readouterr().out.split('\n')[:2] == [f'{database}: constraint_table 1 rows',
                                                       f'{database}: rdf 2 rows']


@needs_postgres
def test_a_null_typed_as_text_in_a_bigint_column_fails_with_the_postgres_error(tmp_path, database, capsys):
    """What made #1176's constraint_table empty on the platform"""
    folder = write(tmp_path, CONSTRAINTS.format("'a'", 'CAST (NULL as TEXT)'))
    assert postgres_load.main(['postgres_load.py', database, folder]) == 1
    error = capsys.readouterr().err
    assert 'shacl-constraints.postgres' in error
    assert 'column "scopeConstraintId" is of type bigint but expression is of type text' in error


@needs_postgres
def test_a_row_that_does_not_arrive_fails(tmp_path, database):
    """An INSERT Postgres takes without an error, but whose rows a later statement drops"""
    folder = write(tmp_path, CONSTRAINTS.format("'a'", 1) + 'DELETE FROM "rdf" WHERE "subject" = \'<a>\';\n')
    with pytest.raises(postgres_load.LoadError, match='rdf: 1 rows in Postgres, 2 in the files'):
        postgres_load.load(database, folder)


@needs_postgres
def test_a_second_load_starts_from_an_empty_database(tmp_path, database):
    folder = write(tmp_path, CONSTRAINTS.format("'a'", 1))
    assert postgres_load.load(database, folder) == {'constraint_table': 1, 'rdf': 2}
    assert postgres_load.load(database, folder) == {'constraint_table': 1, 'rdf': 2}
