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
"""run_number_terms.py [--image IMAGE] [--workdir DIR]

The text of a computed number in Flink (#1209): the classic method's
SQL_DIALECT_NUMBER_TERM (utils.number_term) and the SPARQL ladder's own
evaluator (its UDF sparql_value, `?d + 0`) must write every double alike, by
its value. Runs one batch query in a local Flink of the image of
FlinkSqlGateway/Dockerfile's stage plan, which holds the ladder's jar.
"""

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import lib.utils as utils  # noqa: E402

VALUES = ['7', '3.5', '5.0E-5', '1.0E20', '0', '-0.0', '0.30000000000000004', '0.1', '-2.5', '1.0E-7',
          '1.234567890123456E14', '1.7976931348623157E308', '4.9E-324', '100', '1.0E15', '1.0E16', '61', '4.5']
ROW = re.compile(r'^\|\s+(\d+)\s+\|\s+(.*?)\s+\|\s+(.*?)\s+\|\s*$', re.M)


def values():
    numbers = random.Random(1209)
    return VALUES + [repr(numbers.uniform(-1e6, 1e6)) for _ in range(30)] + \
        [repr(10 ** numbers.uniform(-20, 20)) for _ in range(30)]


def script(texts):
    term = utils.process_sql_dialect('SQL_DIALECT_NUMBER_TERM{d}', False)
    spec = json.dumps(['+', ['s', 0], ['c', '"0"']]).replace("'", "''")
    rows = ', '.join(f"({i}, CAST('{t}' AS DOUBLE))" for i, t in enumerate(texts))
    return ("SET 'execution.target' = 'local';\nSET 'execution.runtime-mode' = 'batch';\n"
            "SET 'sql-client.execution.result-mode' = 'tableau';\n"
            "SET 'sql-client.display.max-column-width' = '400';\n"
            "CREATE TEMPORARY SYSTEM FUNCTION sparql_value AS 'org.industryfusion.sparql.Functions$Value';\n"
            f"SELECT i, {term} AS classic, sparql_value('{spec}', '\"' || CAST(d AS STRING) || '\"') AS ladder "
            f"FROM (VALUES {rows}) AS v(i, d);\n")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', default='iff-flink-plan')
    parser.add_argument('--workdir', default=None)
    args = parser.parse_args(argv)
    workdir = args.workdir or tempfile.mkdtemp()
    os.makedirs(workdir, exist_ok=True)
    texts = values()
    with open(os.path.join(workdir, 'number-terms.sql'), 'w') as handle:
        handle.write(script(texts))
    run = subprocess.run(['docker', 'run', '--rm', '-v', f'{os.path.abspath(workdir)}:/plan:ro', args.image,
                          '/opt/flink/bin/sql-client.sh', '-f', '/plan/number-terms.sql'],
                         capture_output=True, text=True, timeout=900)
    output = re.sub(r'\x1b\[[0-9;]*m', '', run.stdout + run.stderr)
    rows = {int(i): (classic, ladder) for i, classic, ladder in ROW.findall(output)}
    if '[ERROR]' in output or len(rows) != len(texts):
        print(output[-3000:])
        print(f'FAIL: {len(rows)} of {len(texts)} rows')
        return 1
    differ = {texts[i]: row for i, row in rows.items() if row[0] != row[1]}
    for text, (classic, ladder) in differ.items():
        print(f'FAIL: {text}: classic {classic}, ladder {ladder}')
    print(f'{len(rows) - len(differ)} of {len(rows)} numbers written alike by classic and the ladder in Flink')
    return 1 if differ else 0


if __name__ == '__main__':
    sys.exit(main())
