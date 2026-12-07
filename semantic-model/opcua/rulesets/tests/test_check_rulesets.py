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
"""The rule-set check and the core rule set (openspec change gh-1300-opcua-rulesets).

Runs where the SemForge SDK's environment is (ruamel.yaml, rdflib 7); skipped
elsewhere, e.g. in the opcua suite's own environment.
"""
import json
import os
import shutil
import sys

import pytest

pytest.importorskip('ruamel.yaml')

HERE = os.path.dirname(os.path.abspath(__file__))
RULESETS = os.path.dirname(HERE)
SDK = os.path.abspath(os.path.join(RULESETS, '..', '..', 'SemForge-SDK'))
sys.path.insert(0, RULESETS)

import check_rulesets as cr  # noqa: E402

CORE = os.path.join(RULESETS, 'core')
EURANGE = os.path.join('shacl', 'eurange.ttl')


@pytest.fixture
def rulesets(tmp_path):
    """A copy of the rule sets: catalog.yaml and core/."""
    root = tmp_path / 'rulesets'
    root.mkdir()
    shutil.copy(os.path.join(RULESETS, 'catalog.yaml'), root / 'catalog.yaml')
    shutil.copytree(CORE, root / 'core')
    return str(root)


@pytest.fixture
def semforge(monkeypatch):
    """The semforge command of this repository's SDK."""
    monkeypatch.setenv('PYTHONPATH', SDK + os.pathsep + os.environ.get('PYTHONPATH', ''))
    return f'{sys.executable} -m semforge'


def _edit(path, old, new):
    with open(path, encoding='utf-8') as handle:
        text = handle.read()
    assert old in text, old
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text.replace(old, new))


def _version(root, version, catalog=True):
    _edit(os.path.join(root, 'core', 'kms.yaml'), 'version: 1.0.0', f'version: {version}')
    if catalog:
        _edit(os.path.join(root, 'catalog.yaml'), 'version: 1.0.0', f'version: {version}')


def _add_rule(root, name='InstrumentRange'):
    with open(os.path.join(root, 'core', 'shacl', f'{name.lower()}.ttl'), 'w',
              encoding='utf-8') as handle:
        handle.write(f'''@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix opcua: <http://opcfoundation.org/UA/> .
@prefix uarules: <https://industry-fusion.com/rulesets/core/> .
uarules:{name} a sh:NodeShape ;
    dcterms:source "OPC 10000-8, 5.3.2" ;
    sh:targetClass opcua:BaseObjectType ;
    sh:severity sh:Warning ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "never" ; sh:severity sh:Warning ;
        sh:select "SELECT $this WHERE {{ FILTER(false) }}" ] .
''')


# -- the core rule set ---------------------------------------------------------

def test_the_core_rule_set_passes(semforge):
    """Tests of the core rule set: examples met, a firing and a conforming
    example for every rule, coverage 100 %."""
    assert cr.check(RULESETS, None, semforge) == {}


def test_the_eurange_rule():
    rules = cr.read_rules(CORE, 'core')
    rule = rules['https://industry-fusion.com/rulesets/core/EURange']
    assert rule.severity == rule.shape_severity == ['http://www.w3.org/ns/shacl#Warning']
    assert rule.message and len(rule.sparql) == 1
    assert rule.sources == ['OPC 10000-8, 5.3.2']
    # the attributes which carry an EURange, at any depth: no list of types (shacl2flink, attribute targets)
    assert rule.targets == [('http://www.w3.org/ns/shacl#targetSubjectsOf',
                             'http://opcfoundation.org/UA/hasEURange')]


def test_no_entities():
    with open(os.path.join(CORE, 'model-instance.jsonld'), encoding='utf-8') as handle:
        assert json.load(handle) == []


def test_the_core_entry():
    from ruamel.yaml import YAML

    with open(os.path.join(RULESETS, 'catalog.yaml'), encoding='utf-8') as handle:
        entries = YAML(typ='safe').load(handle)['rulesets']
    core = [e for e in entries if e['namespace'] == 'http://opcfoundation.org/UA/']
    assert len(core) == 1 and core[0]['ruleset'] == 'core'
    assert [str(s) for s in core[0]['supports']] == ['1.05']
    assert cr.read_yaml(os.path.join(CORE, 'kms.yaml'))['version'] == core[0]['version']


# -- the form of a rule --------------------------------------------------------

def test_a_second_constraint_in_one_shape(rulesets):
    _edit(os.path.join(rulesets, 'core', EURANGE), '    sh:targetSubjectsOf opcua:hasEURange ;',
          '    sh:targetSubjectsOf opcua:hasEURange ;\n'
          '    sh:sparql [ a sh:SPARQLConstraint ; sh:message "x" ; sh:severity sh:Warning ;\n'
          '        sh:select "SELECT $this WHERE { FILTER(false) }" ] ;')
    problems = cr.check(rulesets, tests=False)['uarules-core']
    assert any('EURange' in p and '2 sh:sparql' in p for p in problems)


@pytest.mark.parametrize('old, new', [
    ('    sh:severity sh:Warning ;\n    sh:sparql', '    sh:sparql'),            # none on the shape
    ('    sh:severity sh:Warning ;\n    sh:sparql', '    sh:severity sh:Violation ;\n    sh:sparql'),
])
def test_severity_in_one_place_only(rulesets, old, new):
    _edit(os.path.join(rulesets, 'core', EURANGE), old, new)
    problems = cr.check(rulesets, tests=False)['uarules-core']
    assert any('EURange' in p and 'sh:severity' in p for p in problems)


@pytest.mark.parametrize('old, new', [
    ('uarules:EURange a sh:NodeShape ;', '[] a sh:NodeShape ;'),
    ('uarules:EURange a sh:NodeShape ;', '<https://example.com/EURange> a sh:NodeShape ;'),
])
def test_a_blank_node(rulesets, old, new):
    _edit(os.path.join(rulesets, 'core', EURANGE), old, new)
    problems = cr.check(rulesets, tests=False)['uarules-core']
    assert any(p.startswith('shacl/eurange.ttl') and 'IRI in' in p for p in problems)


def test_the_rule_documents_only(rulesets):
    with open(os.path.join(rulesets, 'core', 'shacl', 'query.rq'), 'w') as handle:
        handle.write('SELECT * WHERE { ?s ?p ?o }')
    problems = cr.check(rulesets, tests=False)['uarules-core']
    assert any('query.rq' in p for p in problems)


def test_the_coverage_is_declared(rulesets):
    _edit(os.path.join(rulesets, 'core', 'kms.yaml'), 'coverage: 100', 'coverage: 80')
    assert 'kms.yaml must declare tests.coverage: 100' in cr.check(rulesets, tests=False)['uarules-core']


# -- the examples --------------------------------------------------------------

def test_a_rule_without_a_conforming_example(rulesets, semforge):
    shutil.rmtree(os.path.join(rulesets, 'core', 'examples', 'test_EURange', 'good'))
    problems = cr.check(rulesets, None, semforge)['uarules-core']
    assert any('no example in which it holds' in p for p in problems)
    assert not any('no example in which it fires' in p for p in problems)


def test_a_rule_without_an_example(rulesets, semforge):
    """A rule added without an example that asserts it fails, naming the rule."""
    _add_rule(rulesets)
    problems = cr.check(rulesets, None, semforge)['uarules-core']
    assert any('no example in which it fires' in p and 'InstrumentRange' in p for p in problems)


# -- the catalogue -------------------------------------------------------------

def test_catalogue_behind_the_rule_set(rulesets):
    _version(rulesets, '1.1.0', catalog=False)
    problems = cr.check(rulesets, tests=False)['catalog.yaml']
    assert 'uarules-core: the catalogue says 1.0.0, its kms.yaml 1.1.0' in problems


def test_a_rule_set_missing_from_the_catalogue(rulesets):
    shutil.copytree(os.path.join(rulesets, 'core'), os.path.join(rulesets, 'other'))
    report = cr.check(rulesets, tests=False)
    assert 'uarules-other is not in catalog.yaml' in report['catalog.yaml']


# -- the version against the main branch ----------------------------------------

@pytest.fixture
def base(tmp_path):
    """The rule sets as the main branch holds them."""
    root = tmp_path / 'base'
    root.mkdir()
    shutil.copytree(CORE, root / 'core')
    return str(root)


def test_a_new_rule_set(rulesets, tmp_path):
    empty = tmp_path / 'empty'
    empty.mkdir()
    assert cr.check(rulesets, str(empty), tests=False) == {}


def test_unchanged(rulesets, base):
    assert cr.check(rulesets, base, tests=False) == {}


def test_a_query_reformatted(rulesets, base):
    path = os.path.join(rulesets, 'core', EURANGE)
    _edit(path, 'PREFIX ifn: <https://industry-fusion.com/functions/v0.9/>\n',
          'PREFIX fn2: <https://industry-fusion.com/functions/v0.9/>\n')
    _edit(path, 'ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:Low")',
          'fn2:jsonNumber( ?j,"xsd:Body","xsd:Range","xsd:Low" )')
    _edit(path, 'ifn:jsonNumber(?j, "xsd:Body", "xsd:Range", "xsd:High")',
          'fn2:jsonNumber(?j, "xsd:Body", "xsd:Range",\n        "xsd:High")')
    _version(rulesets, '1.0.1')
    assert cr.check(rulesets, base, tests=False) == {}


def test_a_changed_document_needs_a_version(rulesets, base):
    _edit(os.path.join(rulesets, 'core', 'knowledge', 'uarules-core.ttl'),
          'rdfs:label "Rule set', 'rdfs:label "The rule set')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('at least 1.0.1 is required' in p for p in problems)


def test_a_rule_added_with_a_patch_version(rulesets, base):
    _add_rule(rulesets)
    _version(rulesets, '1.0.1')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('InstrumentRange is added' in p and 'at least 1.1.0 is required' in p
               for p in problems)


def test_a_rule_added_with_a_minor_version(rulesets, base):
    _add_rule(rulesets)
    _version(rulesets, '1.1.0')
    assert cr.check(rulesets, base, tests=False) == {}


def test_a_query_changed_with_a_minor_version(rulesets, base):
    _edit(os.path.join(rulesets, 'core', EURANGE), '?v > ?high', '?v >= ?high')
    _version(rulesets, '1.1.0')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('the query of' in p and 'EURange' in p and 'at least 2.0.0 is required' in p
               for p in problems)


def test_a_rule_removed_needs_a_major_version(rulesets, base):
    os.remove(os.path.join(rulesets, 'core', EURANGE))
    _version(rulesets, '1.1.0')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('EURange is removed' in p and '2.0.0' in p for p in problems)


def test_a_severity_changed_needs_a_major_version(rulesets, base):
    _edit(os.path.join(rulesets, 'core', EURANGE), 'sh:severity sh:Warning', 'sh:severity sh:Violation')
    _version(rulesets, '1.0.1')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('the severity of' in p and '2.0.0' in p for p in problems)


def test_a_message_changed(rulesets, base):
    _edit(os.path.join(rulesets, 'core', EURANGE), 'sh:message "{?text}"', 'sh:message "EURange: {?text}"')
    _version(rulesets, '1.0.1')
    assert cr.check(rulesets, base, tests=False) == {}
    assert cr.required_level(os.path.join(base, 'core'), os.path.join(rulesets, 'core'), 'core')[0] == 'patch'


def test_the_command_line(rulesets, base, capsys):
    assert cr.main([rulesets, '--base', base, '--no-tests']) == 0
    assert 'rule sets: ok' in capsys.readouterr().out
    _add_rule(rulesets)
    _version(rulesets, '1.0.1')
    assert cr.main([rulesets, '--base', base, '--no-tests']) == 1
    assert 'uarules-core:' in capsys.readouterr().out


def test_a_changed_target_needs_a_major_version(rulesets, base):
    _edit(os.path.join(rulesets, 'core', EURANGE), 'sh:targetSubjectsOf opcua:hasEURange',
          'sh:targetClass opcua:BaseDataVariableType')
    _version(rulesets, '1.1.0')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('the target of' in p and 'EURange' in p and 'at least 2.0.0 is required' in p
               for p in problems)


SPARQL_TARGET = '''sh:target [ a sh:SPARQLTarget ;
        sh:prefixes [ sh:declare [ sh:prefix "{prefix}" ; sh:namespace "http://opcfoundation.org/UA/"^^xsd:anyURI ] ] ;
        sh:select """SELECT ?this WHERE {{ ?this {prefix}:hasEURange {object} }}""" ]'''


def _sparql_target(root, prefix='opcua', obj='?r'):
    path = os.path.join(root, 'core', EURANGE)
    _edit(path, '@prefix sh:', '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix sh:')
    _edit(path, 'sh:targetSubjectsOf opcua:hasEURange', SPARQL_TARGET.format(prefix=prefix, object=obj))


def test_a_blank_node_target_unchanged(rulesets, base):
    """A SPARQL target is compared by its parsed query: another prefix and other blank-node labels are no
    change of the target, only of the document."""
    _sparql_target(base)
    _sparql_target(rulesets, prefix='ua')
    _version(rulesets, '1.0.1')
    assert cr.check(rulesets, base, tests=False) == {}
    level, reasons, _ = cr.required_level(os.path.join(base, 'core'), os.path.join(rulesets, 'core'), 'core')
    assert level == 'patch' and reasons == [('patch', 'its documents or examples changed')]


def test_a_blank_node_target_changed(rulesets, base):
    _sparql_target(base)
    _sparql_target(rulesets, obj='[]')
    _version(rulesets, '1.1.0')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any('the target of' in p and 'at least 2.0.0 is required' in p for p in problems)


def test_a_syntax_error_is_a_problem(rulesets, base, capsys):
    _edit(os.path.join(rulesets, 'core', EURANGE), 'uarules:EURange a sh:NodeShape ;',
          'uarules:EURange a sh:NodeShape ;;; <')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any(p.startswith('shacl/eurange.ttl: is no valid Turtle') for p in problems)
    assert not any('the target of' in p or 'is removed' in p for p in problems)
    assert cr.main([rulesets, '--base', base, '--no-tests']) == 1
    assert 'uarules-core: shacl/eurange.ttl: is no valid Turtle' in capsys.readouterr().out


def test_a_syntax_error_on_the_base_is_a_problem(rulesets, base):
    _edit(os.path.join(base, 'core', EURANGE), 'uarules:EURange a sh:NodeShape ;',
          'uarules:EURange a sh:NodeShape ;;; <')
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any(p.startswith("the base's shacl/eurange.ttl: is no valid Turtle") for p in problems)


def test_a_base_version_which_is_no_semver(rulesets, base):
    _edit(os.path.join(base, 'core', 'kms.yaml'), 'version: 1.0.0', 'version: 1.0.x')
    _add_rule(rulesets)
    problems = cr.check(rulesets, base, tests=False)['uarules-core']
    assert any("the base's version '1.0.x' is no MAJOR.MINOR.PATCH" in p for p in problems)


def test_the_semforge_cache_is_no_change(rulesets, base):
    """SemForge's local cache, which git ignores, is no document of the rule set."""
    os.makedirs(os.path.join(rulesets, 'core', '.semforge', 'cache'), exist_ok=True)
    with open(os.path.join(rulesets, 'core', '.semforge', 'cache', 'graph.json'), 'w') as handle:
        handle.write('{}')
    assert cr.check(rulesets, base, tests=False) == {}


def test_a_missing_base_directory(rulesets, tmp_path, capsys):
    assert cr.main([rulesets, '--base', str(tmp_path / 'typo'), '--no-tests']) == 2
    assert 'is no directory' in capsys.readouterr().err


def _git(cwd, *args):
    import subprocess

    subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                    '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repository(tmp_path):
    """A git repository whose first commit holds the rule sets below rulesets/."""
    root = tmp_path / 'repository'
    root.mkdir()
    shutil.copy(os.path.join(RULESETS, 'catalog.yaml'), root / 'catalog.yaml')
    _git(root, 'init', '-q')
    _git(root, 'add', 'catalog.yaml')
    _git(root, 'commit', '-q', '-m', 'without rule sets')
    rulesets = root / 'rulesets'
    rulesets.mkdir()
    shutil.copy(os.path.join(RULESETS, 'catalog.yaml'), rulesets / 'catalog.yaml')
    shutil.copytree(CORE, rulesets / 'core')
    _git(root, 'add', 'rulesets')
    _git(root, 'commit', '-q', '-m', 'rule sets')
    return str(rulesets)


def test_the_base_ref(repository, capsys):
    assert cr.main([repository, '--base-ref', 'HEAD', '--no-tests']) == 0
    _add_rule(repository)
    _version(repository, '1.0.1')
    assert cr.main([repository, '--base-ref', 'HEAD', '--no-tests']) == 1
    assert 'at least 1.1.0 is required' in capsys.readouterr().out
    # the first commit has no rule sets: all of them are new
    assert cr.main([repository, '--base-ref', 'HEAD~1', '--no-tests']) == 0


def test_an_unknown_base_ref(repository, capsys):
    assert cr.main([repository, '--base-ref', 'no-such-ref', '--no-tests']) == 2
    assert 'no-such-ref is no ref' in capsys.readouterr().err


def test_nothing_new_about_the_specifications_terms():
    """Every triple the rule set's knowledge states about a term of the core
    namespace is in the core ontology nodeset2owl.py generates."""
    from rdflib import Graph, URIRef

    core = 'http://opcfoundation.org/UA/'
    knowledge = Graph()
    for name in os.listdir(os.path.join(CORE, 'knowledge')):
        knowledge.parse(os.path.join(CORE, 'knowledge', name), format='turtle')
    generated = Graph().parse(os.path.join(RULESETS, '..', 'tests', 'nodeset2owl', 'core_cleaned.ttl'),
                              format='turtle')
    stated = [t for t in knowledge if isinstance(t[0], URIRef) and str(t[0]).startswith(core)]
    assert stated
    assert [t for t in stated if t not in generated] == []
