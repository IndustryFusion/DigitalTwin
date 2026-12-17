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
The text of an alert with several violated members is sorted (openspec
shacl2flink/validation-state, "The text of an alert with several members has a
fixed order", #1234). The run in Flink is tests/flink_plan/run_member_texts.py,
part of make test-flink-plan.
"""
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'flink_plan'))
import run_member_texts  # noqa: E402
from lib.shacl_properties_to_sql import sql_combine_logic  # noqa: E402


def test_flink_sorts_the_texts_in_both_places():
    found = run_member_texts.expressions()
    assert [alias for alias, _ in found] == ['t', 'm']
    for alias, text in found:
        assert f'ARRAY_SORT(ARRAY_AGG(DISTINCT CASE WHEN {alias}.triggered THEN {alias}.text' in text
    # an unsorted aggregate would bring the arrival order back
    assert 'LISTAGG(' not in sql_combine_logic


def test_sqlite_sorts_the_texts_in_both_places():
    found = re.findall(r"('AND\(' \|\| GROUP_CONCAT\(.*?\) \|\| '\)') AS texts", sql_combine_logic)
    assert len(found) == 2
    database = sqlite3.connect(':memory:')
    for text in found:
        alias = re.search(r'DISTINCT (\w+)\.text', text)[1]
        query = f'SELECT {text} FROM (SELECT column1 AS text FROM (VALUES %s)) AS {alias}'
        texts = {database.execute(query % rows).fetchone()[0] for rows in ("('b'), ('a'), ('b')", "('a'), ('b')")}
        assert texts == {'AND(a,b)'}


def test_the_script_runs_both_expressions():
    script = run_member_texts.script()
    assert script.count('GROUP BY g;') == 2 and "SET 'execution.target' = 'local';" in script
