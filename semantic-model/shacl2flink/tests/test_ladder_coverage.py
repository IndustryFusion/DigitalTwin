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
"""The coverage report of CI (tests/ladder_coverage.py, make ladder-coverage) and the README's figures."""
import json
import re
from pathlib import Path

import ladder_coverage
from lib import sparql_coverage

ROOT = Path(__file__).resolve().parent.parent
REPORT = {'engine': 'ladder', 'queries': {'ladder': 11, 'all': 15}, 'shapes': {'ladder': 9, 'all': 13},
          'fallback': [{'shape': 'https://example.org/AnyShape', 'queries': 2, 'reasons': ['the predicate a']}]}


def test_the_semantics_suite_counts_what_classic_compiles():
    ladder, every, reasons = ladder_coverage.semantics_coverage()
    assert every == len(ladder_coverage.semantics.SAME) + len(ladder_coverage.semantics.TEXTS) + \
        len(ladder_coverage.semantics.RULES)
    assert ladder + sum(reasons.values()) == every
    assert not set(ladder_coverage.semantics.REFUSED) & set(ladder_coverage.LADDER_REFUSED)


def test_the_markdown_has_both_rows_and_the_fallbacks(tmp_path, capsys):
    (tmp_path / 'report.json').write_text(json.dumps(REPORT))
    ladder_coverage.main([str(tmp_path / 'report.json')])
    said = capsys.readouterr().out
    ladder, every, _ = ladder_coverage.semantics_coverage()
    assert f'| semantics suite | {ladder} of {every} ' in said
    assert '| e2e KMS | 11 of 15 (73 %) | 9 of 13 |' in said
    assert '| https://example.org/AnyShape | 2 | the predicate a |' in said
    assert '| the predicate |' in said


def test_without_a_report_only_the_suite():
    said = ladder_coverage.markdown()
    assert 'e2e KMS' not in said and 'semantics suite' in said


def test_the_readme_states_the_current_figure_of_the_suite():
    """The README's figure follows the suite: a ladder change that moves it updates the README."""
    ladder, every, _ = ladder_coverage.semantics_coverage()
    readme = (ROOT / 'README.md').read_text()
    assert f'{ladder} of {every} queries ({sparql_coverage.percent(ladder, every)} %)' in readme
    assert re.search(r'goal is 100 %', readme)


def test_the_percent_is_rounded_down():
    assert sparql_coverage.percent(199, 200) == 99
    assert sparql_coverage.percent(0, 0) == 100


def test_a_classic_report_and_no_queries_print_nothing():
    assert sparql_coverage.lines(sparql_coverage.report('classic', {'s': 2}, {})) == []
    assert sparql_coverage.lines(sparql_coverage.report('ladder', {}, {})) == []
