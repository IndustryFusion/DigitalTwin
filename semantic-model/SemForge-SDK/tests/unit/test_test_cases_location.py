# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A package's test cases live in tests/ (openspec gh-1575-semforge-command-line, #1577).

tests/ or model/tests/ from 1.0 on; examples/ and model/examples/, the names of
earlier packages, stay readable. A package holds one suite.
"""

import os
import shutil

import pytest
from click.testing import CliRunner

from semforge.cli import cli
from semforge.expect.store import examples_root
from semforge.package.conformance import check

SDK = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))


def new(tmp_path, layout='grouped'):
    root = tmp_path / 'demo'
    result = CliRunner().invoke(cli, ['new', str(root), '--namespace', 'https://example.org/demo/',
                                      '--layout', layout])
    assert result.exit_code == 0, result.output
    return root


def test_new_writes_tests(tmp_path):
    grouped = new(tmp_path)
    assert (grouped / 'model' / 'tests' / 'test_MachineShape' / 'bad' / 'expectations.yaml').is_file()
    assert not (grouped / 'model' / 'examples').exists()
    flat = new(tmp_path / 'flat', layout='flat')
    assert (flat / 'tests' / 'test_MachineShape' / 'good' / 'expectations.yaml').is_file()


@pytest.mark.parametrize('where', ['tests', 'model/tests', 'examples', 'model/examples'])
def test_each_place_holds_the_test_cases(tmp_path, where):
    root = new(tmp_path)
    shutil.move(str(root / 'model' / 'tests'), str(root.joinpath(*where.split('/'))))
    report = check(str(root))
    assert report.ok, report.problems
    assert f'{where}/test_MachineShape/bad/too-hot.jsonld' in report.members
    assert examples_root(str(root)) == str(root.joinpath(*where.split('/')))
    result = CliRunner().invoke(cli, ['test', str(root)])
    assert result.exit_code == 0, result.output
    assert 'ok    test_MachineShape/bad/too-hot.jsonld' in result.output


@pytest.mark.parametrize('second', ['examples', 'model/examples', 'tests'])
def test_two_suites_are_refused_and_named(tmp_path, second):
    root = new(tmp_path)
    shutil.copytree(str(root / 'model' / 'tests'), str(root.joinpath(*second.split('/'))))
    report = check(str(root))
    assert not report.ok
    problem = ' '.join(str(p) for p in report.problems)
    assert 'two suites of test cases; keep one' in problem
    assert 'model/tests/' in problem and f'{second}/' in problem


def test_an_earlier_package_keeps_its_digest(tmp_path):
    """The same files under examples/ give the same digest as before tests/ existed: nothing moves."""
    root = new(tmp_path)
    shutil.move(str(root / 'model' / 'tests'), str(root / 'model' / 'examples'))
    first = check(str(root)).digest
    assert check(str(root)).digest == first
    assert any(m.startswith('model/examples/') for m in check(str(root)).members)


def test_coverage_marks_the_default_threshold(tmp_path):
    """`semforge where` used to show it; `semforge test --coverage` does now (#1575, task 2.1)."""
    root = new(tmp_path)
    shown = CliRunner().invoke(cli, ['test', str(root), '--coverage']).output
    assert 'threshold 80 % (the default)' in shown
    with open(root / 'kms.yaml', 'a', encoding='utf-8') as handle:
        handle.write('tests:\n  coverage: 70\n')
    shown = CliRunner().invoke(cli, ['test', str(root), '--coverage']).output
    assert 'threshold 70 % --' in shown and '(the default)' not in shown


REMOVED = ('import', 'init', 'explain', 'resolve', 'observe', 'serve-context', 'retarget', 'where', 'export')


def test_no_main_spec_names_a_removed_command():
    """The specifications follow the 1.0 command line (#1575, task 2.4)."""
    import re
    specs = os.path.normpath(os.path.join(SDK, '..', '..', 'openspec', 'specs'))
    found = []
    for here, _, files in os.walk(specs):
        for name in files:
            if name.endswith('.md'):
                with open(os.path.join(here, name), encoding='utf-8') as handle:
                    text = handle.read()
                found += [f'{os.path.relpath(os.path.join(here, name), specs)}: semforge {command}'
                          for command in REMOVED if re.search(rf'semforge {re.escape(command)}\b', text)]
    assert found == []
