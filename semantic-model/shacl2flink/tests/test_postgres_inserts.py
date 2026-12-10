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
The knowledge rows the validation reads from Postgres must load there (#1176).

shacl-constraints.postgres fills constraint_table and constraint_combination_table, which the
job reads by postgres-cdc. Postgres has no assignment cast from text to bigint, so a NULL cast
to TEXT in an INTEGER column fails the whole INSERT: the table stays empty and the job joins
every check against nothing, without an error anywhere in the job. That is what the first
nullable INTEGER column, scopeConstraintId, did. SQLite accepts any type in any column, so
the SQL tests cannot see it; these tests pin the types of the generated NULLs instead.
"""

import os
import re
import tempfile

import pytest

import lib.shacl_properties_to_sql as props
import lib.utils as utils
from tests.test_zero_valued_parameters import PREFIXES

FIXTURE = os.path.join(os.path.dirname(__file__), 'sql-tests', 'kms-constraints', 'test33')

# The tables the generator inserts into Postgres, by name, with their schema.
POSTGRES_TABLES = {
    'constraint_table': utils.constraint_table,
    'constraint_combination_table': utils.constraint_combination_table,
}

NULL = re.compile(r'CAST \(NULL as ([A-Z0-9()]+)\)')


def schema_types(table):
    return [(name, typ) for column in table for name, typ in column.items()]


def fields_of(values):
    """The fields of each row in `VALUES(...), (...)`, split on top-level commas only."""
    rows, fields, current, depth, quoted = [], [], '', 0, False
    for character in values:
        if quoted:
            current += character
            quoted = character != "'"
            continue
        if character == "'":
            quoted = True
            current += character
        elif character == '(':
            depth += 1
            if depth > 1:
                current += character
        elif character == ')':
            depth -= 1
            if depth == 0:
                fields.append(current.strip())
                rows.append(fields)
                fields, current = [], ''
            else:
                current += character
        elif character == ',' and depth == 1:
            fields.append(current.strip())
            current = ''
        elif depth >= 1:
            current += character
    return rows


def assert_nulls_typed_as_columns(statement, table):
    columns = schema_types(table)
    values = statement[statement.index('VALUES') + len('VALUES'):].rstrip().rstrip(';')
    rows = fields_of(values)
    assert rows, statement
    for row in rows:
        assert len(row) == len(columns), row
        for (name, typ), field in zip(columns, row):
            null = NULL.fullmatch(field)
            if null:
                assert null.group(1) == utils.postgres_type(typ), \
                    f'{name} {typ}: a NULL cast to {null.group(1)} does not load into ' \
                    f'{utils.postgres_type(typ)} in Postgres'


def test_a_postgres_null_takes_its_column_type():
    table = [{'id': 'INTEGER'}, {'name': 'STRING'}, {'flag': 'BOOLEAN'}]
    rows = [{'id': None, 'name': None, 'flag': None}, {'id': 2, 'name': 'b', 'flag': True}]
    statements = utils.add_table_values(rows, table, utils.SQL_DIALECT.POSTGRES, 't')
    assert statements == ["INSERT INTO t VALUES"
                          "(CAST (NULL as BIGINT),CAST (NULL as TEXT),CAST (NULL as BOOLEAN)),"
                          " ('2','b','True');"]


@pytest.mark.parametrize('name', sorted(POSTGRES_TABLES))
def test_every_column_of_a_postgres_table_loads_a_null(name):
    """A row of NULLs puts no TEXT expression into a column that is not text."""
    table = POSTGRES_TABLES[name]
    row = {column: None for column, _ in schema_types(table)}
    for statement in utils.add_table_values([row], table, utils.SQL_DIALECT.POSTGRES, name):
        assert_nulls_typed_as_columns(statement, table)


def test_the_generated_postgres_rows_load(tmp_path):
    """The rows built for NOT and XONE nodes (test33) included, whose scopeConstraintId is set."""
    cwd = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    try:
        _, (_, _, _, _, postgres) = props.translate(
            os.path.join(FIXTURE, 'shacl.ttl'), os.path.join(FIXTURE, 'knowledge.ttl'), PREFIXES)
    finally:
        os.chdir(cwd)
    seen = set()
    for line in postgres.split('\n'):
        match = re.match(r'INSERT INTO (\w+) VALUES', line)
        if match and match.group(1) in POSTGRES_TABLES:
            seen.add(match.group(1))
            assert_nulls_typed_as_columns(line, POSTGRES_TABLES[match.group(1)])
    assert seen == set(POSTGRES_TABLES)
    assert re.search(r"'NOT'|'XONE'", postgres), 'test33 lost its NOT/XONE nodes'
