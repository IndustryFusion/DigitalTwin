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

"""The command reference is the CLI's own help (#1564).

docs/commands.md is rendered from the commands' help (semforge.cli.reference);
it fails here when it differs, so a changed option or help text cannot leave
the reference behind. Every command says what it reads and writes, when it is
needed, and gives an example that uses only its own options.
"""

import os
import shlex
import subprocess
import sys

import click
import pytest

from semforge.cli.main import cli
from semforge.cli.reference import FIELDS, anchor, commands, parse, render

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.normpath(os.path.join(HERE, '..', '..', 'docs', 'commands.md'))


def test_the_reference_is_the_cli():
    with open(REFERENCE, encoding='utf-8') as handle:
        written = handle.read()
    assert written == render(), 'docs/commands.md differs from the CLI: run `make docs` and commit it'


def test_every_command_is_in_it_with_its_options():
    with open(REFERENCE, encoding='utf-8') as handle:
        written = handle.read()
    for path, command in commands():
        assert f'\n## semforge {" ".join(path)}\n' in written
        assert f'(#{anchor(path)})' in written
        for option in command.params:
            if isinstance(option, click.Option) and not option.hidden:
                assert f'`{option.opts[0]}' in written or f', {option.opts[0]}' in written, option.opts


@pytest.mark.parametrize('path, command', commands(),
                         ids=lambda value: ' '.join(value) if isinstance(value, tuple) else '')
def test_every_command_says_what_it_reads_writes_when_and_how(path, command):
    summary, _, fields = parse(command.help or '')
    assert summary
    assert sorted(fields) == sorted(FIELDS), f'semforge {" ".join(path)}: {sorted(fields)}'
    assert all(len(text) > 5 for text in fields.values())
    words = shlex.split(fields['Example'])
    assert words[:1 + len(path)] == ['semforge', *path], fields['Example']
    options = {name for option in command.params if isinstance(option, click.Option)
               for name in option.opts + option.secondary_opts}
    arguments = [a for a in command.params if isinstance(a, click.Argument)]
    flags = {name for option in command.params if isinstance(option, click.Option) and option.is_flag
             for name in option.opts + option.secondary_opts}
    positional, rest = [], words[1 + len(path):]
    while rest:
        word = rest.pop(0)
        if word.startswith('-'):
            assert word in options, f'{fields["Example"]}: semforge {" ".join(path)} has no {word}'
            if word not in flags:
                rest.pop(0)
        else:
            positional.append(word)
    assert len(positional) <= sum(a.nargs if a.nargs > 0 else 99 for a in arguments), fields['Example']


def test_groups_name_their_commands():
    for name, command in cli.commands.items():
        if isinstance(command, click.Group):
            assert command.help, name


def test_the_help_prints_the_fields_as_written():
    result = subprocess.run([sys.executable, '-m', 'semforge', 'test', '--help'],
                            capture_output=True, text=True, check=True)
    assert '\n  Reads:   the package, its examples' in result.stdout
    assert '\n  Example: semforge test demo --coverage\n' in result.stdout


def test_a_field_may_go_on_over_further_lines():
    _, body, fields = parse('Do it.\n\n    Text.\n\n    \b\n    Reads:   a\n             b\n'
                            '    Writes:  c\n    When:    d\n    Example: semforge x\n    ')
    assert body == ['Text.']
    assert fields == {'Reads': 'a b', 'Writes': 'c', 'When': 'd', 'Example': 'semforge x'}


def test_a_block_that_is_not_the_fields_is_code():
    _, body, _ = parse('Do it.\n\n    \b\n      semforge x \\\n          --y\n')
    assert body == [('code', 'semforge x \\\n    --y')]
