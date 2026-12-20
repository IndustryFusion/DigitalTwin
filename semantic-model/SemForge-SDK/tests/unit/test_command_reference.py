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
the reference behind. Every command says what it does and when to use it,
what it reads and writes, gives an example that uses only its own options, and
names the sections of docs/concept.md that explain its words; every option is
described.
"""

import os
import re
import shlex
import subprocess
import sys

import click
from click.testing import CliRunner
import pytest

from semforge.cli.main import cli
from semforge.cli.reference import FIELDS, anchor, commands, parse, render, sections, slug

HERE = os.path.dirname(os.path.abspath(__file__))
REFERENCE = os.path.normpath(os.path.join(HERE, '..', '..', 'docs', 'commands.md'))
CONCEPT = os.path.normpath(os.path.join(HERE, '..', '..', 'docs', 'concept.md'))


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
    assert len(parse(command.help or '')[1]) >= 1, f'semforge {" ".join(path)} has no description'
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


def test_every_option_is_described():
    for path, command in commands(groups=True):
        for option in command.params:
            if isinstance(option, click.Option) and not option.hidden:
                assert (option.help or '').strip(), f'semforge {" ".join(path)} {option.opts[0]}'


def test_every_section_the_help_names_is_in_the_concept_page():
    with open(CONCEPT, encoding='utf-8') as handle:
        headings = {slug(line[3:].strip()) for line in handle if line.startswith('## ')}
    for path, command in commands(groups=True):
        see = parse(command.help or '')[2].get('See', '')
        for section in sections(see):
            assert slug(section) in headings, f'semforge {" ".join(path)}: no section "{section}" in concept.md'


# The technical words the help may use; each has a row in the glossary of docs/concept.md
# with its meaning and an example (#1564, the term audit).
TERMS = ('archive', 'assemble', 'attribute', 'checksum', 'compacted form', 'component', 'constraint',
         'context', 'coverage', 'data view', 'digest', 'draft', 'entity', 'entity type',
         'expectations', 'test case', 'format', 'IRI', 'knowledge', 'kms.yaml', 'layout', 'local context', 'model',
         'namespace', 'NGSI-LD', 'NGSI-LD vocabulary', 'OPC UA', 'override', 'pinned', 'prefix', 'publish',
         'published context', 'release record', 'residue', 'rule', 'severity', 'shape', 'shapes', 'SHACL',
         'shacl2flink', 'SHA256SUMS', 'SPARQL', 'threshold', 'violation')
# Jargon the help must not use unless it is one of TERMS: a word here without a glossary row fails.
JARGON = TERMS + ('scratchpad', 'tier', 'provenance', 'fixpoint', 'triple', 'artifact', 'hash',
                  'capability', 'profile', 'cooked', 'proposal', 'evidence', 'datasetid', 'dependency',
                  'dependencies', 'vendored', 'flat package', 'kms triple', 'focus node')


def glossary():
    """{term: (meaning, example)} of the glossary of docs/concept.md."""
    with open(CONCEPT, encoding='utf-8') as handle:
        text = handle.read().split('## Glossary', 1)[1]
    rows = [line.split(' | ') for line in text.splitlines() if line.startswith('| ') and not line.startswith('| Term')
            and not line.startswith('|---')]
    return {re.sub(r'<[^>]+>', '', row[0][2:]).strip(): (row[1].strip(), row[2].rstrip(' |').strip())
            for row in rows}


def test_the_page_links_every_glossary_term_to_its_row():
    """Each glossary row has an anchor, the page links every one, and every link has its row."""
    with open(CONCEPT, encoding='utf-8') as handle:
        body, glossary_text = handle.read().split('## Glossary', 1)
    anchors = set(re.findall(r'id="(g-[a-z0-9-]+)"', glossary_text))
    links = set(re.findall(r'\]\(#(g-[a-z0-9-]+)\)', body))
    assert len(anchors) == len(glossary())
    assert links - anchors == set(), 'links without a glossary row'
    assert anchors - links == set(), 'glossary terms the page never links'


def test_every_term_has_a_meaning_and_an_example_in_the_glossary():
    entries = glossary()
    for term in TERMS:
        assert term in entries, f'"{term}" is not in the glossary of docs/concept.md'
        meaning, example = entries[term]
        assert len(meaning) > 20 and example, term


def test_the_help_uses_only_jargon_the_glossary_explains():
    import re
    entries = glossary()
    for path, command in commands(groups=True):
        texts = [command.help or ''] + [p.help or '' for p in command.params if isinstance(p, click.Option)]
        text = ' '.join(texts).lower()
        for word in JARGON:
            if re.search(r'(?<![\w-])' + re.escape(word.lower()) + r'(?![\w-])', text):
                assert word in entries, f'semforge {" ".join(path)} says "{word}", which the glossary lacks'


def test_the_help_prints_the_fields_as_written():
    result = subprocess.run([sys.executable, '-m', 'semforge', 'test', '--help'],
                            capture_output=True, text=True, check=True)
    assert '\n  Reads:   the package, its test cases' in result.stdout
    assert '\n  See:     docs/concept.md: Model and test cases\n' in result.stdout
    assert '\n  Example: semforge test demo --coverage\n' in result.stdout


def test_a_field_may_go_on_over_further_lines():
    _, body, fields = parse('Do it.\n\n    Text.\n\n    \b\n    Reads:   a\n             b\n'
                            '    Writes:  c\n    Example: semforge x\n    See:     docs/concept.md: A; B\n    ')
    assert body == ['Text.']
    assert fields == {'Reads': 'a b', 'Writes': 'c', 'Example': 'semforge x', 'See': 'docs/concept.md: A; B'}
    assert sections(fields['See']) == ['A', 'B']
    assert slug('Versions, archives and publishing') == 'versions-archives-and-publishing'


def test_a_block_that_is_not_the_fields_is_code():
    _, body, _ = parse('Do it.\n\n    \b\n      semforge x \\\n          --y\n')
    assert body == [('code', 'semforge x \\\n    --y')]


# Commands that left the 1.0 command line (#1564, Marcel's decisions of 2026-12-20): import (its
# proposals could not be accepted; #1567), init (merged into new), explain (test --shape), and
# resolve, observe, serve-context, retarget, where and export (no author needs them; export's
# compile check is part of check).
REMOVED = ('import', 'init', 'explain', 'resolve', 'observe', 'serve-context', 'retarget', 'where', 'export')
USER_DOCS = ('README.md', 'docs/README.md', 'docs/installation.md', 'docs/concept.md', 'docs/getting-started.md',
             'docs/opcua-package.md', 'docs/commands.md', 'vscode/README.md', '../kms/README.md',
             '../kms/example/README.md', '../../README.md')


@pytest.mark.parametrize('name', REMOVED)
def test_a_removed_command_is_gone(name):
    assert name not in cli.commands
    result = CliRunner().invoke(cli, [name, '--help'])
    assert result.exit_code != 0


@pytest.mark.parametrize('page', USER_DOCS)
def test_no_page_names_a_removed_command(page):
    import re
    sdk = os.path.normpath(os.path.join(HERE, '..', '..'))
    with open(os.path.join(sdk, page), encoding='utf-8') as handle:
        text = handle.read()
    for name in REMOVED:
        assert not re.search(rf'semforge {re.escape(name)}\b', text), f'{page} names `semforge {name}`'
