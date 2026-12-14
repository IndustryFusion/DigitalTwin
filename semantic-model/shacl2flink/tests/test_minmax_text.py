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

"""The text of a sh:min/maxInclusive/Exclusive violation (#1266).

A number beyond the bound says so; "not comparable" is only for a value that
is no number. Whether a value is a number is decided by one pattern on both
targets (SQL_DIALECT_NUMBER), so SQLite does not read "abc" as 0 where Flink
finds no number.
"""

import re
import sqlite3

import pytest
from jinja2 import Template

import lib.utils as utils
from lib.shacl_properties_to_sql import sql_check_property_minmax

COLUMNS = ('this', 'constraint_id', 'severity', 'parentPath', 'printPath', 'propertyPath', 'val',
           '`index`', 'edeleted', 'adeleted', 'attr_typ', 'typ', 'bound')
BOUNDS = {'MaxInclusive': '<=', 'MinInclusive': '>=', 'MaxExclusive': '<', 'MinExclusive': '>'}


def render(name, sqlite):
    sql = Template(sql_check_property_minmax).render(sqlite=sqlite, operator=BOUNDS[name],
                                                     comparison_value='bound', minmaxname=name)
    return utils.process_sql_dialect(sql, sqlite)


def texts(name, value, bound):
    """The texts the SQLite check reports for one attribute."""
    conn = sqlite3.connect(':memory:')
    # SQLite's `X REGEXP Y` is regexp(Y, X): pattern first.
    conn.create_function('regexp', 2, lambda p, v: v is not None and re.search(p, v) is not None)
    conn.execute(f"CREATE TABLE A1 ({', '.join(COLUMNS)}, `instance` DEFAULT '[0]')")
    conn.execute(f"INSERT INTO A1 ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                 ('urn:x:1', 1, 'warning', '', 'p', 'p', value, 0, False, False,
                  'https://uri.etsi.org/ngsi-ld/Property', 'https://uri.etsi.org/ngsi-ld/Property', bound))
    return [row[5] for row in conn.execute(render(name, True)).fetchall()]


@pytest.mark.parametrize('name, value, bound', [('MaxInclusive', '2', '1'), ('MaxInclusive', 2, '1'),
                                                ('MinInclusive', '0', '1'), ('MaxExclusive', '1', '1'),
                                                ('MinExclusive', '1.0', '1'), ('MaxInclusive', '1e3', '1')])
def test_a_number_beyond_the_bound_names_the_bound(name, value, bound):
    assert texts(name, value, bound) == [
        f'Model validation for Property p failed for urn:x:1. Value {value} is not {BOUNDS[name]} {bound}.']


@pytest.mark.parametrize('name', sorted(BOUNDS))
@pytest.mark.parametrize('value', ['abc', ' 5 ', '5d'])
def test_a_value_that_is_no_number_is_not_comparable(name, value):
    assert texts(name, value, '1') == [
        f'Model validation for Property p failed for urn:x:1. Value {value} not comparable with 1.']


@pytest.mark.parametrize('name, value', [('MaxInclusive', '1'), ('MaxInclusive', '-3.5'), ('MinInclusive', '1'),
                                         ('MaxExclusive', '0.5'), ('MinExclusive', '2')])
def test_a_number_within_the_bound_is_no_violation(name, value):
    assert texts(name, value, '1') == []


@pytest.mark.parametrize('name', sorted(BOUNDS))
def test_both_targets_read_the_value_by_the_number_pattern(name):
    template = Template(sql_check_property_minmax).render(sqlite=True, operator=BOUNDS[name],
                                                          comparison_value='bound', minmaxname=name)
    assert 'SQL_DIALECT_NUMBER{val}' in template
    assert not re.search(r'CAST\(\s*val\b', template, re.IGNORECASE)
    for sqlite in (True, False):
        assert utils.NUMBER_TEXT in render(name, sqlite)
