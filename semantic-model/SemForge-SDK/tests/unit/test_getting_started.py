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

"""The getting-started guide runs as written (#1330).

docs/getting-started.md, run by guides.run: every command in it, in order, in
one empty directory, with `semforge` on the path. test_installation.py runs it
once more with SemForge installed by `uv tool install`.
"""

import os
import stat
import sys

import pytest

import guides

HERE = os.path.dirname(os.path.abspath(__file__))
GUIDE = os.path.normpath(os.path.join(HERE, '..', '..', 'docs', 'getting-started.md'))


def test_every_block_is_run_or_says_why_not():
    assert guides.unmarked(guides.read(GUIDE)) == []


def test_the_guide_has_the_steps_the_issue_asks_for():
    run = ' '.join(c for kind, _, language, block in guides.steps(guides.read(GUIDE)) if language == 'bash'
                   for c, _ in guides.commands(block))
    for command in ('semforge new', 'semforge validate', 'semforge import', 'semforge check', 'semforge test',
                    'semforge verify', 'semforge version', 'semforge pack', 'semforge publish',
                    'semforge component add', 'semforge override', 'semforge assemble', 'semforge compact'):
        assert command in run, f'the guide runs no `{command}`'


def test_every_link_leads_to_a_file():
    assert guides.broken_links(GUIDE) == []


def check_results(work):
    """What the guide leaves behind."""
    assert (work / 'dist' / 'demo-0.2.0.kms.zip').is_file()
    assert (work / 'deploy' / 'line-0.1.0.kms.zip').is_file()


@pytest.fixture
def shell(tmp_path):
    """A directory with `semforge` on the path: the SDK under test, offline."""
    tools = tmp_path / 'bin'
    tools.mkdir()
    shim = tools / 'semforge'
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m semforge "$@"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    work = tmp_path / 'work'
    work.mkdir()
    environment = dict(os.environ, PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}')
    # As a user runs it: the unit tests' conftest points new packages at the
    # repository's vocabulary, which would hide what `semforge init` really pins.
    environment.pop('SEMFORGE_NGSILD', None)
    return work, environment


def test_the_guide_runs_as_written(shell):
    work, environment = shell
    assert guides.run(guides.read(GUIDE), work, environment) >= 20
    check_results(work)
