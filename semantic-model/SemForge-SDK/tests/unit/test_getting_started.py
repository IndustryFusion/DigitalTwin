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

Every `bash` block of getting-started.md is run, line by line and in order, in
one empty directory; a block after `<!-- file: path -->` is written to that
path, after `<!-- append: path -->` appended to it. A command exits 0 unless
its line ends in `# exits N`. Any other block must say why it is not run
(`<!-- not run: reason -->`), so a command cannot hide in the guide untested.
"""

import os
import re
import stat
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
GUIDE = os.path.normpath(os.path.join(HERE, '..', '..', 'getting-started.md'))
FENCE = re.compile(r'(?:<!-- (file|append|not run): ?([^>]*?) -->\n)?```(\w*)\n(.*?)```', re.S)
EXITS = re.compile(r'\s+# exits (\d+)\s*$')


def steps():
    """[(kind, target, language, text)] of the guide, in order."""
    with open(GUIDE, encoding='utf-8') as handle:
        text = handle.read()
    return [(m.group(1) or '', m.group(2) or '', m.group(3), m.group(4)) for m in FENCE.finditer(text)]


def commands(block):
    """(command, expected exit code) for every command line of a bash block."""
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        expected = EXITS.search(line)
        yield (EXITS.sub('', line) if expected else line), int(expected.group(1)) if expected else 0


def test_every_block_is_run_or_says_why_not():
    for kind, target, language, _ in steps():
        if language == 'bash':
            assert not kind, f'a bash block marked "{kind}: {target}"'
        else:
            assert kind in ('file', 'append', 'not run'), \
                f'a {language or "plain"} block neither written nor marked <!-- not run: reason -->'
            assert target.strip(), f'a {kind} marker without a target or a reason'


def test_the_guide_has_the_steps_the_issue_asks_for():
    run = ' '.join(c for kind, _, language, block in steps() if language == 'bash' for c, _ in commands(block))
    for command in ('semforge new', 'semforge validate', 'semforge import', 'semforge check', 'semforge test',
                    'semforge verify', 'semforge version', 'semforge pack', 'semforge publish',
                    'semforge component add', 'semforge override', 'semforge assemble', 'semforge compact'):
        assert command in run, f'the guide runs no `{command}`'


def test_every_link_leads_to_a_file():
    with open(GUIDE, encoding='utf-8') as handle:
        links = re.findall(r'\]\(([^)]+)\)', handle.read())
    local = [link.split('#')[0] for link in links if not link.startswith('http')]
    assert local
    missing = [link for link in local if not os.path.exists(os.path.join(os.path.dirname(GUIDE), link))]
    assert missing == []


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
    ran = 0
    for kind, target, language, block in steps():
        if kind in ('file', 'append'):
            path = work / target.strip()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, 'a' if kind == 'append' else 'w', encoding='utf-8') as handle:
                handle.write(block)
            continue
        if language != 'bash':
            continue
        for command, expected in commands(block):
            result = subprocess.run(['bash', '-c', command], cwd=work, env=environment,
                                    capture_output=True, text=True, timeout=600)
            assert result.returncode == expected, \
                f'`{command}` exited {result.returncode}, the guide says {expected}:\n' \
                f'{result.stdout[-2000:]}\n{result.stderr[-2000:]}'
            ran += 1
    assert ran >= 20
    assert (work / 'dist' / 'demo-0.2.0.kms.zip').is_file()
    assert (work / 'deploy' / 'line-0.1.0.kms.zip').is_file()
