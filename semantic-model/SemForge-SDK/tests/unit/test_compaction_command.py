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

"""`semforge compact` (openspec gh-1153-kms-compaction).

The compacted form is the source package with a knowledge that holds only
what validation reads. It checks itself before it is written, says where it
came from, and gives the source's validation and test results.
"""

import filecmp
import os
import shutil

import pytest
import rdflib
import rdflib.compare
from click.testing import CliRunner

import semforge
from semforge.cli import cli
from semforge.errors import PackageError
from semforge.package import compaction
from semforge.package import components as comp
from semforge.package.compaction import compact
from semforge.package.conformance import check
from semforge.package.releases import PublishRefused, publish

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'kms', 'example'))
KB = rdflib.Namespace('https://industryfusion.github.io/contexts/example/v0/base_knowledge/')


@pytest.fixture
def example(tmp_path):
    target = str(tmp_path / 'example')
    shutil.copytree(EXAMPLE, target, ignore=shutil.ignore_patterns('.kms', '.semforge'))
    return target


def _examples(root):
    found = []
    for where, _, files in os.walk(os.path.join(root, 'examples')):
        found.extend(os.path.relpath(os.path.join(where, f), root) for f in files if f.endswith('.jsonld'))
    return sorted(found)


def _knowledge(root):
    g = rdflib.Graph()
    for rel in check(root, parse=False).roles['knowledge']:
        g.parse(os.path.join(root, rel))
    return g


# --- Compact a package ---------------------------------------------------------------------------

def test_compacted_form_verifies_and_the_source_is_unchanged(example, tmp_path):
    before = check(example).digest
    out = str(tmp_path / 'out' / 'example')
    result = compact(example, out)
    report = check(out)
    assert report.ok, report.problems
    assert check(example).digest == before
    assert report.name == 'example' and report.version == check(example).version
    assert result.before == len(_knowledge(example))
    assert result.after == len(_knowledge(out)) < result.before


def test_cli_compacts_packs_and_prints_the_counts(example, tmp_path):
    out = str(tmp_path / 'out' / 'example')
    result = CliRunner().invoke(cli, ['compact', example, '-o', out, '--pack'])
    assert result.exit_code == 0, result.output
    version = check(example, parse=False).version
    archive = os.path.join(str(tmp_path / 'out'), f'example-{version}.kms.zip')
    assert os.path.isfile(archive)
    before = len(_knowledge(example))
    after = len(_knowledge(out))
    assert f'{before}' in result.output and f'{after}' in result.output
    assert 'knowledge' in result.output


def test_output_that_is_not_empty_is_refused(example, tmp_path):
    out = tmp_path / 'busy'
    out.mkdir()
    (out / 'file.txt').write_text('x')
    with pytest.raises(PackageError) as refused:
        compact(example, str(out))
    assert str(out) in str(refused.value)
    assert os.listdir(out) == ['file.txt']


def test_cli_reports_a_refusal_with_exit_code_2(example, tmp_path):
    out = tmp_path / 'busy'
    out.mkdir()
    (out / 'file.txt').write_text('x')
    result = CliRunner().invoke(cli, ['compact', example, '-o', str(out)])
    assert result.exit_code == 2
    assert str(out) in result.output


# --- The compacted form of a package (contracts/kms-package) -------------------------------------

def test_every_member_but_the_knowledge_is_unchanged(example, tmp_path):
    out = str(tmp_path / 'out')
    compact(example, out)
    source, compacted = check(example, parse=False), check(out, parse=False)
    assert compacted.roles['knowledge'] == ['knowledge/knowledge.ttl']
    for role in ('shacl', 'model-instance'):
        assert compacted.roles[role] == source.roles[role]
        for rel in source.roles[role]:
            assert filecmp.cmp(os.path.join(example, rel), os.path.join(out, rel), shallow=False)
    for rel in _examples(example) + ['context.jsonld', 'vocabulary/ngsild.ttl']:
        assert filecmp.cmp(os.path.join(example, rel), os.path.join(out, rel), shallow=False), rel
    assert _examples(out) == _examples(example)


def test_compacted_knowledge_is_a_subset_of_the_source(example, tmp_path):
    out = str(tmp_path / 'out')
    compact(example, out)
    source = _knowledge(example)
    compacted = _knowledge(out)
    assert 0 < len(compacted) < len(source)
    grounded = {t for t in compacted if not any(isinstance(x, rdflib.BNode) for x in t)}
    assert grounded <= set(source)


# --- A compacted form records its source ----------------------------------------------------------

def test_compacted_from_names_digest_version_and_counts(example, tmp_path):
    out = str(tmp_path / 'out')
    result = compact(example, out)
    record = comp._descriptor(out)['compactedFrom']
    assert record['digest'] == check(example).digest
    assert record['semforge'] == semforge.__version__
    assert record['knowledge'] == {'before': result.before, 'after': result.after}


# --- Compaction is deterministic ----------------------------------------------------------------

def test_twice_in_two_directories_gives_one_digest(example, tmp_path):
    first = compact(example, str(tmp_path / 'one' / 'example'))
    second = compact(example, str(tmp_path / 'two' / 'elsewhere'))
    assert first.digest == second.digest == check(str(tmp_path / 'one' / 'example')).digest


# --- Compaction checks that validation is unchanged ----------------------------------------------

def test_the_check_compares_the_model_and_every_example(example, tmp_path):
    from semforge.expect import load_expectations

    result = compact(example, str(tmp_path / 'out'))
    assert result.models == 1 + len(load_expectations(example).examples) > 1


def test_a_dropped_triple_validation_needed_refuses(example, tmp_path, monkeypatch):
    real = compaction.select

    def careless(shapes, knowledge):
        selection = real(shapes, knowledge)
        selection.kept.remove((None, KB.isValidFor, None))
        return selection

    monkeypatch.setattr(compaction, 'select', careless)
    out = str(tmp_path / 'out')
    with pytest.raises(PackageError) as refused:
        compact(example, out)
    message = str(refused.value)
    assert 'differ' in message
    assert '.jsonld' in message
    assert not os.path.exists(out)


# --- A package with components is compacted from its assembled form ----------------------------

def test_package_with_components_is_refused(example, tmp_path):
    with open(os.path.join(example, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('components:\n- name: other\n  version: 1.0.0\n  digest: sha256:' + '0' * 64 + '\n')
    with pytest.raises(PackageError) as refused:
        compact(example, str(tmp_path / 'out'))
    assert 'semforge compact' in str(refused.value)


def test_the_command_assembles_a_package_with_components_first(tmp_path):
    """`semforge compact` assembles by itself (#1564); the compacted form names the package with its
    components as its source."""
    runner = CliRunner()
    base, line, out = tmp_path / 'demo', tmp_path / 'line', tmp_path / 'deploy'
    assert runner.invoke(cli, ['new', str(base), '--namespace', 'https://example.org/demo/']).exit_code == 0
    archive = str(tmp_path / 'demo-0.1.0.kms.zip')
    assert runner.invoke(cli, ['pack', str(base), '-o', archive]).exit_code == 0
    assert runner.invoke(cli, ['new', str(line), '--namespace', 'https://example.org/line/']).exit_code == 0
    assert runner.invoke(cli, ['component', 'add', archive, '--to', str(line)]).exit_code == 0
    done = runner.invoke(cli, ['compact', str(line), '-o', str(out), '--pack'])
    assert done.exit_code == 0, done.output
    assert 'assembled line 0.1.0 with its components first' in done.output
    assert compaction.compacted_from(str(out))['digest'] == check(str(line)).digest
    assert os.path.isfile(str(tmp_path / 'line-0.1.0.kms.zip'))


# --- A compacted form is not published -----------------------------------------------------------

def test_publish_refuses_a_compacted_form(example, tmp_path):
    out = str(tmp_path / 'out')
    compact(example, out)
    with pytest.raises(PublishRefused) as refused:
        publish(out, output=str(tmp_path / 'x.kms.zip'))
    assert check(example).digest in ' '.join(refused.value.problems)
    assert not os.path.exists(str(tmp_path / 'x.kms.zip'))


def test_tests_on_the_compacted_form_give_the_sources_results(example, tmp_path):
    out = str(tmp_path / 'out')
    compact(example, out)
    runner = CliRunner()
    source = runner.invoke(cli, ['test', example])
    compacted = runner.invoke(cli, ['test', out])
    assert source.exit_code == compacted.exit_code
    assert source.output.splitlines()[1:] == compacted.output.splitlines()[1:]


def test_validate_on_the_compacted_form_gives_the_sources_results(example, tmp_path):
    out = str(tmp_path / 'out')
    compact(example, out)
    runner = CliRunner()
    source = runner.invoke(cli, ['validate', example])
    compacted = runner.invoke(cli, ['validate', out])
    assert source.exit_code == compacted.exit_code
    assert source.output.splitlines()[1:] == compacted.output.splitlines()[1:]


def test_blank_nodes_get_the_same_labels_whatever_the_parse_order(tmp_path):
    """Two equal lists of one subject, and a restriction: interchangeable blank nodes are labelled
    the same way however rdflib happened to hold them."""
    text = '''
@prefix ex: <http://example.org/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:a ex:values ( "x" "y" ) , ( "x" "y" ) , ( "y" "x" ) .
ex:C rdfs:subClassOf [ a owl:Restriction ; owl:onProperty ex:p ; owl:someValuesFrom ex:D ] .
'''
    outputs = set()
    for attempt in range(6):
        g = rdflib.Graph()
        g.parse(data=text, format='turtle')
        shuffled = rdflib.Graph()
        triples = sorted(g, key=str)
        for triple in (triples if attempt % 2 else reversed(triples)):
            shuffled.add(triple)
        path = tmp_path / f'k{attempt}.ttl'
        compaction._write_knowledge(str(path), shuffled)
        outputs.add(path.read_text())
        again = rdflib.Graph()
        again.parse(str(path), format='turtle')
        assert rdflib.compare.isomorphic(again, g)
    assert len(outputs) == 1


def test_blank_nodes_no_iri_reaches_are_reported(example, tmp_path):
    """A query reading rdf:first keeps every list cell, also those whose owner's predicate is dropped."""
    with open(os.path.join(example, 'knowledge.ttl'), 'a', encoding='utf-8') as handle:
        handle.write('\n<urn:x:a> <urn:x:dimensions> ( 5 ) .\n')
    with open(os.path.join(example, 'shacl.ttl'), 'a', encoding='utf-8') as handle:
        handle.write('\n<urn:x:S> a <http://www.w3.org/ns/shacl#NodeShape> ; '
                     '<http://www.w3.org/ns/shacl#targetSubjectsOf> '
                     '<http://www.w3.org/1999/02/22-rdf-syntax-ns#first> .\n')
    out = str(tmp_path / 'out')
    result = CliRunner().invoke(cli, ['compact', example, '-o', out])
    assert result.exit_code == 0, result.output
    assert 'warning   1 kept blank node(s) are reached from no IRI' in result.output
    plain = CliRunner().invoke(cli, ['compact', EXAMPLE, '-o', str(tmp_path / 'plain')])
    assert 'warning' not in plain.output


def test_pack_never_replaces_an_archive(example, tmp_path):
    """The compacted form has the source's name and version: packed beside a directory that already
    holds the source's archive, it would replace it. Refused, nothing written."""
    parent = tmp_path / 'out'
    parent.mkdir()
    version = check(example, parse=False).version
    archive = parent / f'example-{version}.kms.zip'
    archive.write_bytes(b'the source archive')
    out = str(parent / 'example-compact')
    result = CliRunner().invoke(cli, ['compact', example, '-o', out, '--pack'])
    assert result.exit_code == 2
    assert str(archive) in result.output
    assert archive.read_bytes() == b'the source archive'
    assert not os.path.exists(out)
