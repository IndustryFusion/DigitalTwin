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
The coverage of SPARQL_ENGINE=ladder (alpha) as Markdown, for the step summary
of CI (make ladder-coverage; openspec shacl2flink/sparql-compilation, "The
coverage is documented and shown in CI").

    ladder_coverage.py [<sparql-coverage.json of the e2e KMS>]

The semantics suite: every query of tests/test_sparql_semantics.py that classic
compiles (SAME, TEXTS, RULES), less those the ladder refuses
(LADDER_REFUSED of tests/test_sparql_ladder_semantics.py, which that suite
proves exact). Each query is a shape of its own there, so queries and shapes
are the same. The e2e KMS: its build's report (lib/sparql_coverage.py).
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import test_sparql_semantics as semantics  # noqa: E402
from test_sparql_ladder_semantics import LADDER_REFUSED  # noqa: E402
from lib.sparql_coverage import percent  # noqa: E402


def semantics_coverage():
    every = len(semantics.SAME) + len(semantics.TEXTS) + len(semantics.RULES)
    return every - len(LADDER_REFUSED), every, collections.Counter(LADDER_REFUSED.values())


def markdown(report=None):
    ladder, every, reasons = semantics_coverage()
    out = ['## SPARQL ladder coverage (alpha)', '',
           'Goal: 100 % of the queries. Queries the ladder refuses run on classic, per shape.', '',
           '| | Queries on the ladder | Shapes on the ladder |', '|---|---|---|',
           f'| semantics suite | {ladder} of {every} ({percent(ladder, every)} %) | the same |']
    if report is not None:
        queries, shapes = report['queries'], report['shapes']
        share = percent(queries['ladder'], queries['all'])
        out.append(f"| e2e KMS | {queries['ladder']} of {queries['all']} ({share} %) "
                   f"| {shapes['ladder']} of {shapes['all']} |")
    out += ['', '### Why the semantics suite falls back', '', '| Refused for | Queries |', '|---|---|']
    out += [f'| {reason} | {count} |'
            for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))]
    if report is not None and report['fallback']:
        out += ['', '### The e2e KMS on classic', '', '| Shape | Queries | Refused for |', '|---|---|---|']
        out += [f"| {entry['shape']} | {entry['queries']} | {'; '.join(entry['reasons'])} |"
                for entry in report['fallback']]
    return '\n'.join(out) + '\n'


def main(args):
    report = None
    if args:
        with open(args[0]) as handle:
            report = json.load(handle)
    sys.stdout.write(markdown(report))


if __name__ == '__main__':
    main(sys.argv[1:])
