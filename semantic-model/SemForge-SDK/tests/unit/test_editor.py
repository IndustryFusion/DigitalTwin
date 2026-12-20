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

"""M6: the editor service.

Everything here runs without starting a server. That is the point of keeping
analysis.py protocol-free -- if these needed an LSP session, the editor layer
would have become the semantic engine.
"""

import json
import os

import pytest

from semforge.editor import analyse, definition_at, hover_at
from semforge.editor.analysis import package_root


@pytest.fixture(scope='module')
def analysis(request):
    root = os.path.join(os.path.dirname(__file__), '..', 'corpus', 'kms')
    findings, package = analyse(os.path.abspath(root))
    return list(findings.values())[0], package


def test_package_root_is_found_from_any_artifact(corpus_path):
    for name in ('shacl.ttl', 'knowledge.ttl', 'model-instance.jsonld'):
        assert package_root(os.path.join(corpus_path, name)) == \
            os.path.abspath(corpus_path)


def test_package_root_is_none_outside_a_package(tmp_path):
    assert package_root(str(tmp_path)) is None


def test_findings_about_shapes_land_on_the_shapes_file(corpus_path):
    """A violation is the shape's business, so it is reported against the shape.

    Entity identity and the vocabulary a document uses are the document's
    business and land on the .jsonld -- the two exceptions, and only because a
    JSON position index exists for it.
    """
    findings, _ = analyse(corpus_path)
    assert list(findings)[0].endswith('shacl.ttl')
    for path, items in findings.items():
        kinds = {finding.kind for finding in items}
        if path.endswith('shacl.ttl'):
            assert not kinds & {'identity', 'vocabulary'}
        elif path.endswith('knowledge.ttl'):
            # A class's own business lands on its declaration: the kms's
            # base:SeverityClass holds severity levels without being declared
            # a kind of sh:Severity.
            assert {f.code for f in items} == {'severity-unlinked'}, items
        else:
            assert path.endswith('.jsonld'), path
            # A violation of the model also lands on the row it is about.
            assert kinds <= {'identity', 'vocabulary', 'violation'}, kinds


def test_every_finding_has_a_real_line(analysis):
    items, _ = analysis
    assert items
    for finding in items:
        assert finding.line >= 1


def test_a_firing_constraint_is_not_a_problem_on_its_shape(analysis):
    """The violation is on the data row; a copy on the shape led every click
    in the Problems panel into the .ttl."""
    items, _ = analysis
    assert not [f for f in items if f.kind == 'fires']


def test_unexercised_constraints_are_hints(analysis):
    """VS Code lists no hints in the Problems panel: they outnumbered the
    violations there."""
    items, _ = analysis
    unexercised = [f for f in items if f.kind == 'unexercised']
    assert unexercised and {f.severity for f in unexercised} == {'hint'}


def test_unexercised_constraints_are_aggregated_per_shape(analysis):
    """One finding per shape, not one per constraint.

    Per-constraint, a package with a single example puts a finding on nearly
    every line, and a warning nobody can read is a warning nobody acts on.
    """
    items, _ = analysis
    unexercised = [f for f in items if f.kind == 'unexercised']
    assert unexercised
    assert len(unexercised) == len({f.subject for f in unexercised})
    assert len(unexercised) < 15
    assert 'no example that makes them fire' in unexercised[0].message


def test_the_dead_shape_warning_reaches_the_editor(analysis):
    """The H6 signal, where an author will actually notice it."""
    items, _ = analysis
    message = ' '.join(f.message for f in items if f.kind == 'unexercised')
    assert 'looks exactly like one that is satisfied' in message


def test_a_view_declaration_error_is_an_editor_error(tmp_path, corpus):
    import shutil

    package = tmp_path / 'pkg'
    package.mkdir()
    shutil.copy(corpus.sources['knowledge'], package / 'knowledge.ttl')
    shutil.copy(corpus.sources['model'], package / 'model-instance.jsonld')
    (package / 'shacl.ttl').write_text('''
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/> .
ex:S a sh:NodeShape ; sh:targetClass ex:C ;
    sh:sparql [ a sh:SPARQLConstraints ; sh:select """
SELECT $this (COUNT(?v) AS ?n) WHERE { $this ex:a [ ex:v ?v ] } GROUP BY $this
""" ] .
''')
    findings, _ = analyse(str(package))
    items = list(findings.values())[0]
    views = [f for f in items if f.kind == 'view']
    assert views and views[0].severity == 'error'
    assert views[0].line == 4


def test_hover_describes_a_shape(analysis):
    _, package = analysis
    markdown = hover_at(package, 'CartridgeShape')
    assert 'imported-shacl' in markdown
    assert 'declared' in markdown


def test_hover_on_nothing_is_empty(analysis):
    _, package = analysis
    assert hover_at(package, '') == ''
    assert hover_at(package, 'NotAThing') == ''


def test_definition_crosses_from_shapes_to_the_ontology(analysis):
    """The navigation nothing else in the toolchain can do.

    shacl.ttl and knowledge.ttl are related only through the graph, so an
    editor cannot follow `sh:path iffBaseEntities:hasStrength` to the
    owl:ObjectProperty that declares it without the semantic model.
    """
    _, package = analysis
    found = definition_at(package, 'hasStrength')
    assert found is not None
    path, line = found
    assert path.endswith('knowledge.ttl') and line > 1


def test_definition_finds_a_shape_in_the_shapes_file(analysis):
    _, package = analysis
    path, line = definition_at(package, 'CartridgeShape')
    assert path.endswith('shacl.ttl') and line >= 1


def test_definition_of_nothing_is_none(analysis):
    _, package = analysis
    assert definition_at(package, 'NoSuchThing') is None
    assert definition_at(package, '') is None


# --- the protocol layer, exercised without a session -------------------------

def test_the_server_module_imports_and_maps_severities():
    from semforge.editor import protocol, validation

    assert set(validation.SEVERITY) == {'error', 'warning', 'information', 'hint'}
    assert protocol.server is not None


def test_word_extraction_at_a_cursor():
    from lsprotocol import types

    from semforge.editor.documents import _word_at

    class Document:
        lines = ['    sh:path iffBaseEntities:hasStrength ;\n']

    assert _word_at(Document(), types.Position(0, 30)) == 'hasStrength'
    assert _word_at(Document(), types.Position(9, 0)) == ''


def test_token_extraction_keeps_the_prefix():
    """References need the term as written; the local name is ambiguous."""
    from lsprotocol import types

    from semforge.editor.documents import _token_at

    class Document:
        lines = ['    sh:path iffBaseEntities:hasStrength ;\n',
                 ':CartridgeShape a sh:NodeShape .\n',
                 '    "type": "iffBaseEntities:Filter",\n',
                 '    sh:class <http://ex.org/Thing> .\n']

    def at(line, character):
        return _token_at(Document(), types.Position(line, character))

    assert at(0, 30) == 'iffBaseEntities:hasStrength'
    assert at(1, 3) == ':CartridgeShape'
    assert at(2, 22) == 'iffBaseEntities:Filter'
    assert at(2, 6) == 'type'
    assert at(3, 20) == '<http://ex.org/Thing>'
    assert at(9, 0) == ''


def test_uri_round_trip():
    from semforge.editor.protocol import path_to_uri, uri_to_path

    path = '/tmp/a package/shacl.ttl'
    assert uri_to_path(path_to_uri(path)) == path


def test_the_extension_manifest_is_valid_and_points_at_the_server():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    manifest = os.path.join(here, 'SemForge-SDK', 'vscode', 'package.json') \
        if os.path.basename(here) != 'SemForge-SDK' \
        else os.path.join(here, 'vscode', 'package.json')
    with open(manifest) as handle:
        data = json.load(handle)
    assert data['main'] == './src/extension.js'
    assert 'vscode-languageclient' in data['dependencies']
    assert any('shacl.ttl' in event for event in data['activationEvents'])

    source = os.path.join(os.path.dirname(manifest), 'src', 'extension.js')
    with open(source) as handle:
        text = handle.read()
    assert 'semforge.editor.server' in text, \
        'the extension must launch the SDK server, not reimplement it'


def _vscode_dir():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(here, 'vscode')


def test_f5_has_a_launch_configuration():
    """Without this, F5 offers a debugger picker instead of the extension host.

    The documented "press F5" is only true when .vscode/launch.json exists in
    the extension folder, and shipping the instruction without the file is what
    made the first setup attempt fail.
    """
    with open(os.path.join(_vscode_dir(), '.vscode', 'launch.json')) as handle:
        launch = json.load(handle)

    configurations = launch['configurations']
    assert configurations
    assert all(c['type'] == 'extensionHost' for c in configurations)
    assert any(any(a.startswith('--extensionDevelopmentPath') for a in c['args'])
               for c in configurations)


def test_the_launch_configuration_opens_a_real_package():
    """The dev host should land on something worth looking at."""
    with open(os.path.join(_vscode_dir(), '.vscode', 'launch.json')) as handle:
        first = json.load(handle)['configurations'][0]

    folder = [a for a in first['args']
              if not a.startswith('--')][0].replace('${workspaceFolder}', _vscode_dir())
    resolved = os.path.abspath(folder)
    assert os.path.isdir(resolved)
    # semantic-model/kms is a directory of packages; default links to one.
    assert os.path.exists(os.path.join(resolved, 'kms', 'default', 'shacl.ttl')), \
        'the extension host should open a folder containing a package'


# --- starting from scratch ---------------------------------------------------

def test_the_kms_is_a_package_on_its_own(corpus_path):
    """Opening kms/example directly must work: it is the folder you want to
    edit. kms/ itself is a directory of packages, not one."""
    import os

    # corpus/kms -> corpus -> tests -> SemForge-SDK -> semantic-model
    kms = os.path.abspath(
        os.path.join(corpus_path, '..', '..', '..', '..', 'kms'))
    example = os.path.join(kms, 'example')
    assert package_root(os.path.join(example, 'shacl.ttl')) == example
    assert package_root(os.path.join(kms, 'README.md')) is None


def test_the_extension_searches_upward_for_the_sdk():
    """Open kms/ and the SDK is a SIBLING, not a child.

    Searching only downwards fell through to the system python3, which has no
    semforge -- so the server exited and the view showed nothing, with no way
    to tell that from "there is nothing here".
    """
    source = open(os.path.join(_vscode_dir(), 'src', 'interpreter.js')).read()
    assert 'function upwards(' in source
    assert 'VENV_PATHS' in source
    assert "['SemForge-SDK', 'venv', 'bin', 'python']" in source


def test_the_extension_preflights_the_interpreter():
    """A language server that exits immediately looks like one with nothing to
    say, so the interpreter is checked before it is launched."""
    source = open(os.path.join(_vscode_dir(), 'src', 'extension.js')).read()
    assert 'function canImport(' in source
    assert 'import semforge' in source
    assert 'showErrorMessage' in source


def test_a_doctor_command_exists_and_is_declared():
    """Self-diagnosis beats hunting through an output channel."""
    with open(os.path.join(_vscode_dir(), 'package.json')) as handle:
        manifest = json.load(handle)
    commands = {c['command'] for c in manifest['contributes']['commands']}
    assert 'semforge.doctor' in commands

    source = open(os.path.join(_vscode_dir(), 'src', 'extension.js')).read()
    assert "registerCommand('semforge.doctor'" in source


def test_activation_covers_a_package_without_shapes_open():
    with open(os.path.join(_vscode_dir(), 'package.json')) as handle:
        manifest = json.load(handle)
    events = manifest['activationEvents']
    assert any('model-instance.jsonld' in e for e in events)
    assert any('shacl.ttl' in e for e in events)


def test_a_prefix_finding_is_said_once():
    """A generator binds a namespace the same way in every file it writes;
    one finding per file buried the violations in the Problems panel."""
    root = os.path.join(os.path.dirname(__file__), '..', 'corpus', 'opcua-pumps')
    findings, _ = analyse(root)
    said = [(f.subject, f.message.split(' (the same in')[0])
            for items in findings.values() for f in items if f.kind == 'prefix']
    assert said, 'the OPC UA corpus names namespaces the package does not'
    assert len(said) == len(set(said)), sorted(said)
