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
The text of an alert with several violated members (#1234): sorted, whatever
the order in which their verdicts arrive. Takes the two expressions from the
generator's own template (lib/shacl_properties_to_sql.py, sql_combine_logic)
and runs them in a local Flink of the image of FlinkSqlGateway/Dockerfile's
stage plan, over the same members in both orders, one twice, one that did not
fire, and a group in which none fired.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from lib.shacl_properties_to_sql import sql_combine_logic  # noqa: E402

EXPRESSION = re.compile(r"(NULLIF\(ARRAY_JOIN\(.*?\), ''\)) AS texts", re.S)
# group, triggered, text: in this order
MEMBERS = [(1, True, 'b'), (1, True, 'a'), (2, True, 'a'), (2, True, 'b'), (3, True, 'b'), (3, False, 'c'),
           (3, True, 'a'), (3, True, 'b'), (4, False, 'a'), (5, True, 'a')]
EXPECTED = {1: 'a AND b', 2: 'a AND b', 3: 'a AND b', 4: 'nothing', 5: 'a'}
ROW = re.compile(r'^\|\s+(\d+)\s+\|\s+(\d+)\s+\|\s+(.*?)\s+\|\s*$', re.M)


def expressions():
    """The expressions with the alias of their member rows."""
    return [(re.search(r'WHEN (\w+)\.triggered', found)[1], found) for found in EXPRESSION.findall(sql_combine_logic)]


def script():
    rows = ', '.join(f"({g}, {str(t).upper()}, '{x}')" for g, t, x in MEMBERS)
    queries = [f"SELECT {n} AS expression, g, COALESCE({text}, 'nothing') AS texts "
               f"FROM (VALUES {rows}) AS {alias}(g, triggered, text) GROUP BY g;"
               for n, (alias, text) in enumerate(expressions())]
    return '\n'.join(["SET 'execution.target' = 'local';", "SET 'execution.runtime-mode' = 'batch';",
                      "SET 'sql-client.execution.result-mode' = 'tableau';"] + [' '.join(q.split()) for q in queries]) \
        .replace('triggered, text)', 'triggered, `text`)').replace('.text ', '.`text` ') + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', default='iff-flink-plan')
    parser.add_argument('--workdir', default=None)
    args = parser.parse_args(argv)
    workdir = args.workdir or tempfile.mkdtemp()
    os.makedirs(workdir, exist_ok=True)
    with open(os.path.join(workdir, 'member-texts.sql'), 'w') as handle:
        handle.write(script())
    run = subprocess.run(['docker', 'run', '--rm', '-v', f'{os.path.abspath(workdir)}:/plan:ro', args.image,
                          '/opt/flink/bin/sql-client.sh', '-f', '/plan/member-texts.sql'],
                         capture_output=True, text=True, timeout=900)
    output = re.sub(r'\x1b\[[0-9;]*m', '', run.stdout + run.stderr)
    found = {(int(n), int(g)): text for n, g, text in ROW.findall(output)}
    expected = {(n, g): text for n in range(len(expressions())) for g, text in EXPECTED.items()}
    if '[ERROR]' in output or found != expected:
        raise SystemExit(f'Flink joins the members as {found}, expected {expected}\n{output[-3000:]}')
    print(f'{len(expected)} groups of members: the same text whatever their order')


if __name__ == '__main__':  # pragma: no cover
    main()
