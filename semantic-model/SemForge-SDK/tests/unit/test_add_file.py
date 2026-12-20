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

"""`semforge add` puts a file into a role of a package (#1329).

openspec semforge-sdk/package-tools: "Add a file to a role", "A file that
cannot be added changes nothing", "add reports what the file changed".
"""

import json
import os

import pytest
from click.testing import CliRunner

from semforge.cli import cli
from semforge.package import load
from semforge.package.addfile import Refused, plan
from semforge.package.scaffold import create_package

PLANT = '''@prefix plant: <https://example.org/plant/> .
@prefix demoEntities: <https://example.org/demo/entities/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

plant:Press a owl:Class ;
    rdfs:subClassOf demoEntities:Machine ;
    rdfs:label "Press" .

plant:hasForce a owl:DatatypeProperty ;
    rdfs:domain plant:Press ;
    rdfs:label "kN" .
'''

RULES = '''@prefix demoShacl: <https://example.org/demo/shapes/> .
@prefix demoEntities: <https://example.org/demo/entities/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .

demoShacl:StateShape a sh:NodeShape ;
    sh:targetClass demoEntities:Machine ;
    sh:property [ sh:path demoEntities:hasState ; sh:maxCount 1 ] .
'''

CONTEXT = 'https://example.org/demo/context.jsonld'


def machine(number, temperature=21.5, context=CONTEXT):
    return {
        'id': f'urn:demo:machine:{number}',
        'type': 'demoEntities:Machine',
        'demoEntities:hasState': {'type': 'Property', 'value': {'@id': 'demoKnowledge:state_ON'}},
        'demoEntities:hasTemperature': {
            'type': 'Property',
            'value': {'@value': temperature, '@type': 'http://www.w3.org/2001/XMLSchema#double'}},
        '@context': context,
    }


@pytest.fixture
def demo(tmp_path):
    """A grouped package as `semforge new` writes it, and a directory of files to add"""
    package = tmp_path / 'demo'
    package.mkdir()
    create_package(str(package), name='demo', namespace='https://example.org/demo/')
    files = tmp_path / 'files'
    files.mkdir()
    return package, files


@pytest.fixture
def flat(tmp_path):
    package = tmp_path / 'flat'
    package.mkdir()
    create_package(str(package), name='flat', namespace='https://example.org/demo/', layout='flat')
    files = tmp_path / 'files'
    files.mkdir()
    return package, files


def snapshot(directory):
    """Every file of the tree with its content, but the loader's cache, which
    every command that reads the package writes"""
    found = {}
    for root, directories, names in os.walk(directory):
        directories[:] = [d for d in directories if d != '.semforge']
        for name in names:
            path = os.path.join(root, name)
            with open(path, 'rb') as handle:
                found[os.path.relpath(path, directory)] = handle.read()
    return found


def write(directory, name, text):
    path = directory / name
    path.write_text(text if isinstance(text, str) else json.dumps(text, indent=2))
    return str(path)


def run(*args):
    return CliRunner().invoke(cli, ['add', *args])


# ---------------------------------------------------------------- where the file goes

def test_an_ontology_into_a_role_file_makes_it_a_directory_keeping_the_file(demo):
    package, files = demo
    before = (package / 'knowledge.ttl').read_bytes()
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    assert result.exit_code == 0, result.output
    assert not (package / 'knowledge.ttl').exists()
    assert (package / 'knowledge' / 'knowledge.ttl').read_bytes() == before
    assert (package / 'knowledge' / 'plant.ttl').read_text() == PLANT
    loaded = load(str(package))
    assert sorted(os.path.basename(f) for f in loaded.files('knowledge')) == ['knowledge.ttl', 'plant.ttl']
    assert 'move knowledge.ttl -> knowledge/knowledge.ttl' in result.output
    assert 'class plant:Press' in result.output
    assert 'property plant:hasForce' in result.output


def test_shapes_into_a_role_directory_leave_its_other_files_alone(demo):
    package, files = demo
    os.makedirs(package / 'shacl')
    os.rename(package / 'shacl.ttl', package / 'shacl' / 'machine.ttl')
    kept = (package / 'shacl' / 'machine.ttl').read_bytes()
    result = run(write(files, 'rules.ttl', RULES), '--as', 'shacl', '--to', str(package))
    assert result.exit_code == 0, result.output
    assert (package / 'shacl' / 'machine.ttl').read_bytes() == kept
    assert (package / 'shacl' / 'rules.ttl').read_text() == RULES
    assert 'shape demoShacl:StateShape' in result.output
    assert 'move' not in result.output


def test_entities_into_a_grouped_model(demo):
    package, files = demo
    result = run(write(files, 'plant.jsonld', [machine(2)]), '--as', 'model', '--to', str(package))
    assert result.exit_code == 0, result.output
    assert not (package / 'model' / 'model-instance.jsonld').exists()
    assert (package / 'model' / 'model-instance' / 'model-instance.jsonld').is_file()
    assert (package / 'model' / 'model-instance' / 'plant.jsonld').is_file()
    assert '1 demoEntities:Machine' in result.output
    assert len(load(str(package)).files('model')) == 2


def test_entities_into_a_flat_model(flat):
    package, files = flat
    result = run(write(files, 'plant.jsonld', [machine(2)]), '--as', 'model', '--to', str(package))
    assert result.exit_code == 0, result.output
    assert sorted(os.listdir(package / 'model-instance')) == ['model-instance.jsonld', 'plant.jsonld']
    assert not (package / 'model-instance.jsonld').exists()


def test_an_empty_role_file_gives_way_to_the_file(demo):
    package, files = demo
    (package / 'knowledge.ttl').write_text('@prefix plant: <https://example.org/plant/> .\n')
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    # the emptied knowledge declares none of the scaffold's terms: check says so
    assert result.exit_code == 1, result.output
    assert os.listdir(package / 'knowledge') == ['plant.ttl']
    assert 'remove the empty knowledge.ttl' in result.output


def test_the_package_the_current_directory_is_in(demo, monkeypatch):
    package, files = demo
    source = write(files, 'plant.ttl', PLANT)
    monkeypatch.chdir(package / 'model')
    assert run(source, '--as', 'knowledge').exit_code == 0
    assert (package / 'knowledge' / 'plant.ttl').is_file()


# ---------------------------------------------------------------- refusals change nothing

def refused(package, result, *words):
    assert result.exit_code == 2, result.output
    assert 'nothing changed' in result.output
    for word in words:
        assert word in result.output, result.output


def test_a_name_clash_is_refused(demo):
    package, files = demo
    run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    before = snapshot(package)
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    refused(package, result, 'plant.ttl', 'already in the knowledge')
    assert snapshot(package) == before


def test_the_name_of_the_role_file_itself_is_a_clash(demo):
    package, files = demo
    before = snapshot(package)
    result = run(write(files, 'knowledge.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    refused(package, result, 'knowledge.ttl')
    assert snapshot(package) == before


def test_turtle_is_no_model(demo):
    package, files = demo
    before = snapshot(package)
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'model', '--to', str(package))
    refused(package, result, 'the model takes JSON-LD')
    assert snapshot(package) == before


def test_json_ld_is_no_knowledge(demo):
    package, files = demo
    before = snapshot(package)
    result = run(write(files, 'plant.jsonld', [machine(2)]), '--as', 'knowledge', '--to', str(package))
    refused(package, result, 'knowledge takes Turtle')
    assert snapshot(package) == before


def test_json_without_entities_is_no_model(demo):
    package, files = demo
    before = snapshot(package)
    result = run(write(files, 'plant.jsonld', [{'name': 'press'}]), '--as', 'model', '--to', str(package))
    refused(package, result, 'NGSI-LD entities')
    assert snapshot(package) == before


def test_a_file_that_does_not_parse_names_the_file_and_the_line(demo):
    package, files = demo
    before = snapshot(package)
    broken = write(files, 'broken.ttl', RULES.replace('sh:maxCount 1 ]', 'sh:maxCount 1 '))
    result = run(broken, '--as', 'shacl', '--to', str(package))
    refused(package, result, 'broken.ttl', 'line')
    assert snapshot(package) == before


def test_json_that_does_not_parse_names_the_line(demo):
    package, files = demo
    before = snapshot(package)
    result = run(write(files, 'plant.jsonld', '[\n{"id": "urn:x",\n'), '--as', 'model', '--to', str(package))
    refused(package, result, 'plant.jsonld:3')
    assert snapshot(package) == before


def test_a_context_the_package_cannot_answer_offline_is_refused(demo):
    package, files = demo
    before = snapshot(package)
    entities = [machine(2, context='https://unknown.invalid/context.jsonld')]
    result = run(write(files, 'plant.jsonld', entities), '--as', 'model', '--to', str(package))
    refused(package, result, 'https://unknown.invalid/context.jsonld', CONTEXT)
    assert snapshot(package) == before


def test_a_package_that_does_not_load_with_the_file_is_refused(demo):
    package, files = demo
    # Two forms of the role: the loader takes the file and ignores the directory, so the
    # directory's new file would vanish without a word.
    os.makedirs(package / 'knowledge')
    with pytest.raises(Refused, match='exists beside'):
        plan(str(package), write(files, 'plant.ttl', PLANT), 'knowledge')
    before = snapshot(package)
    refused(package, run(str(files / 'plant.ttl'), '--as', 'knowledge', '--to', str(package)), 'exists beside')
    assert snapshot(package) == before


def test_a_load_that_fails_in_the_copy_changes_nothing(demo, monkeypatch):
    package, files = demo
    from semforge.package import addfile
    real = addfile.loader.load
    calls = []

    def failing(path, *args, **kwargs):
        calls.append(path)
        if len(calls) > 1:
            raise ValueError('a broken load')
        return real(path, *args, **kwargs)
    monkeypatch.setattr(addfile.loader, 'load', failing)
    before = snapshot(package)
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(package))
    refused(package, result, 'does not load with plant.ttl', 'a broken load')
    assert snapshot(package) == before
    assert not [n for n in os.listdir(package.parent) if n.startswith('.semforge-add-')]


# ---------------------------------------------------------------- the report

def test_new_violations_are_named_and_the_file_is_added(demo):
    package, files = demo
    result = run(write(files, 'plant.jsonld', [machine(2, temperature=150.0)]),
                 '--as', 'model', '--to', str(package))
    assert result.exit_code == 0, result.output
    assert '1 new violation(s)' in result.output
    assert 'urn:demo:machine:2' in result.output
    assert 'MaxInclusiveConstraintComponent' in result.output
    # the scaffold's own test cases fire too, but they are not the model
    assert 'urn:demo:machine:1' not in result.output.split('new violation(s)')[1].split('error(s)')[0]


def test_an_error_of_check_exits_1_with_the_file_added(demo):
    package, files = demo
    speed = RULES.replace('StateShape', 'SpeedShape').replace('hasState ; sh:maxCount 1', 'hasSpeed ; sh:minCount 1')
    result = run(write(files, 'speed.ttl', speed), '--as', 'shacl', '--to', str(package))
    assert result.exit_code == 1, result.output
    assert 'undeclared-path' in result.output
    assert (package / 'shacl' / 'speed.ttl').is_file()


def test_a_dry_run_writes_nothing_and_reports_the_same(demo, tmp_path):
    package, files = demo
    source = write(files, 'plant.ttl', PLANT)
    before = snapshot(package)
    dry = CliRunner(mix_stderr=False).invoke(cli, ['add', source, '--as', 'knowledge', '--to', str(package),
                                                   '--dry-run'])
    assert dry.exit_code == 0, dry.output
    assert snapshot(package) == before
    assert 'dry run: nothing was written' in dry.stderr
    real = CliRunner(mix_stderr=False).invoke(cli, ['add', source, '--as', 'knowledge', '--to', str(package)])
    assert real.exit_code == 0
    assert dry.stdout == real.stdout
    assert snapshot(package) != before


def test_a_packed_package_is_refused(demo, tmp_path):
    package, files = demo
    archive = tmp_path / 'demo.kms.zip'
    assert CliRunner().invoke(cli, ['pack', str(package), '-o', str(archive)]).exit_code == 0
    result = run(write(files, 'plant.ttl', PLANT), '--as', 'knowledge', '--to', str(archive))
    assert result.exit_code == 2
    assert 'read-only' in result.output
