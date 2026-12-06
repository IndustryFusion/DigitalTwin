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
"""owl2kms.py --rulesets and lib/rulesets.py (openspec gh-1300-opcua-rulesets, opcua/kms-packaging).

The scenarios that assemble a package need the SemForge SDK: they run with the
command line in $SEMFORGE, or the repository's SDK when it can be imported,
and are skipped otherwise (the opcua-kms-packages job runs them on the pump
package).
"""

import glob
import os
import shutil
import subprocess  # nosec B404
import sys

import pytest
import yaml

import owl2kms
from lib import rulesets
from lib.kms_package import PackagingError

CORE = 'http://opcfoundation.org/UA/'
DI = 'http://opcfoundation.org/UA/DI/'
PUMPS = 'http://opcfoundation.org/UA/Pumps/'
SDK = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..', 'SemForge-SDK'))
HEADER = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
          '@prefix sh: <http://www.w3.org/ns/shacl#> .\n')


def _semforge():
    """A semforge command line that runs, or None."""
    candidates = [os.environ.get('SEMFORGE', ''), os.path.join(SDK, 'venv', 'bin', 'semforge')]
    for command in candidates:
        if command and shutil.which(command.split()[0]):
            return command
    probe = subprocess.run([sys.executable, '-c', 'import semforge.cli'], capture_output=True,
                           env=dict(os.environ, PYTHONPATH=SDK), check=False)  # nosec B603
    if probe.returncode == 0:
        return f'env PYTHONPATH={SDK} {sys.executable} -m semforge'
    return None


SEMFORGE = _semforge()
needs_sdk = pytest.mark.skipif(SEMFORGE is None, reason='the SemForge SDK is not available')


def _catalog(tmp_path, supports=('1.05',)):
    path = tmp_path / 'catalog.yaml'
    path.write_text(yaml.safe_dump({'rulesets': [
        {'namespace': CORE, 'ruleset': 'core', 'version': '1.0.0', 'supports': list(supports)}]}))
    return rulesets.load_catalog(str(path))


# --- the catalogue and the option --------------------------------------------------

def test_the_repository_catalogue_names_the_core_rule_set():
    """The core entry (opcua/rulesets): the catalogue maps the core namespace to rulesets/core."""
    [entry] = rulesets.load_catalog()
    assert (entry.namespace, entry.ruleset, entry.supports) == (CORE, 'core', ['1.05'])
    assert os.path.isfile(os.path.join(entry.path, 'kms.yaml'))


def test_a_malformed_catalogue_entry_is_named(tmp_path):
    path = tmp_path / 'catalog.yaml'
    path.write_text('rulesets:\n  - namespace: x\n')
    with pytest.raises(PackagingError, match=r'rulesets\[0\]'):
        rulesets.load_catalog(str(path))


@pytest.mark.parametrize('text, expected', [('all', 'all'), ('none', 'none'), ('', 'all'),
                                            ('core', {'core'}), (' core , ', {'core'})])
def test_the_option(tmp_path, text, expected):
    assert rulesets.parse_choice(text, _catalog(tmp_path)) == expected


def test_unknown_abbreviation(tmp_path):
    """Unknown abbreviation: the error names foo."""
    with pytest.raises(PackagingError, match='foo') as caught:
        rulesets.parse_choice('core,foo', _catalog(tmp_path))
    assert 'core,' not in str(caught.value).split('knows')[0]


# --- the choice --------------------------------------------------------------------

def test_supported_version(tmp_path):
    """Supported version: core 1.05.03, uarules-core supports 1.05 -- held without a warning."""
    result = rulesets.choose(_catalog(tmp_path), {CORE: '1.05.03'})
    assert [h.entry.ruleset for h in result.held] == ['core'] and result.warnings == []


def test_another_minor_version(tmp_path):
    """Another minor version: held, the warning names the core specification, 1.04.11 and 1.05."""
    result = rulesets.choose(_catalog(tmp_path), {CORE: '1.04.11'})
    assert [h.entry.ruleset for h in result.held] == ['core']
    [warning] = result.warnings
    assert CORE in warning and '1.04.11' in warning and '1.05' in warning and 'held' in warning


@pytest.mark.parametrize('version', ['2.00.00', '', 'draft'])
def test_another_major_version_or_none(tmp_path, version):
    """Another major version (or none recorded): left out, the warning names the specification."""
    result = rulesets.choose(_catalog(tmp_path), {CORE: version})
    assert result.held == []
    [warning] = result.warnings
    assert CORE in warning and '1.05' in warning and 'left out' in warning
    assert (version or 'no version') in warning


def test_specifications_without_a_rule_set_are_noted(tmp_path):
    """Pump example: DI, Machinery and Pumps have no rule set."""
    result = rulesets.choose(_catalog(tmp_path), {CORE: '1.05.03', DI: '1.04.0', PUMPS: '1.0.0'})
    assert [h.specification for h in result.held] == [CORE]
    assert result.notes == [f'{DI} has no rule set', f'{PUMPS} has no rule set']


def test_a_list_holds_only_what_it_names_and_notes_nothing(tmp_path):
    catalog = _catalog(tmp_path)
    assert rulesets.choose(catalog, {CORE: '1.05.03', DI: '1'}, {'core'}).notes == []
    assert rulesets.choose(catalog, {DI: '1'}, {'core'}).held == []


def test_none_holds_nothing(tmp_path):
    result = rulesets.choose(_catalog(tmp_path), {CORE: '1.05.03'}, 'none')
    assert (result.held, result.warnings, result.notes) == ([], [], [])


def test_a_namespace_matches_with_or_without_its_closing_slash(tmp_path):
    assert rulesets.choose(_catalog(tmp_path), {CORE.rstrip('/'): '1.05.03'}).held


def test_the_versions_of_the_ontologies(tmp_path):
    """The model version is the text nodeset2owl.py records; a number (base.ttl's 0.1) is none."""
    path = tmp_path / 'o.ttl'
    path.write_text(HEADER + f'<{CORE}> a owl:Ontology ; owl:versionInfo "1.05.03" .\n'
                    f'<{DI}> a owl:Ontology .\n'
                    '<https://example.org/base/> a owl:Ontology ; owl:versionInfo 0.1 .\n')
    assert rulesets.ontologies([str(path)]) == {CORE: '1.05.03', DI: '', 'https://example.org/base/': ''}


def test_a_vocabulary_is_not_noted(tmp_path):
    """Only a nodeset's model -- an ontology that records a model version -- is a specification."""
    result = rulesets.choose(_catalog(tmp_path), {'http://opcfoundation.org/rdf/uacore#': '', PUMPS: '1.0.0'})
    assert result.notes == [f'{PUMPS} has no rule set']


# --- owl2kms -----------------------------------------------------------------------

def _inputs(src, core_version='1.05.03'):
    """The chain's output on a tiny model: a core ontology with a version, DI,
    and an instance ontology importing both."""
    src.mkdir(parents=True, exist_ok=True)
    version = f' ; owl:versionInfo "{core_version}"' if core_version else ''
    # The terms uarules-core restates, as the generated core ontology states them.
    (src / 'core.owl.ttl').write_text(HEADER + f'<{CORE}> a owl:Ontology{version} .\n'
                                      f'<{CORE}BaseObjectType> a owl:Class .\n'
                                      f'<{CORE}hasEURange> a owl:ObjectProperty ; '
                                      '<http://www.w3.org/2000/01/rdf-schema#subPropertyOf> '
                                      '<http://opcfoundation.org/rdf/uacore#semanticBridgeReferenceType> .\n')
    (src / 'di.owl.ttl').write_text(HEADER + f'<{DI}> a owl:Ontology ; owl:versionInfo "1.04.0" ; '
                                    f'owl:imports <file://{src}/core.owl.ttl> .\n')
    (src / 'instance.owl.ttl').write_text(HEADER + '<http://example.org/instance/> a owl:Ontology ; '
                                          f'owl:imports <file://{src}/di.owl.ttl> .\n')
    (src / 'shacl.ttl').write_text(HEADER + '<http://example.org/S> a sh:NodeShape ; '
                                   f'sh:targetClass <{CORE}BaseObjectType> .\n')
    (src / 'instances.jsonld').write_text('[]\n')
    (src / 'context.jsonld').write_text(
        '{"@context": ["https://industryfusion.github.io/contexts/staging/opcua/v0.2/context.jsonld"]}\n')
    return str(src / 'instance.owl.ttl')


def _owl2kms(src, out, *extra):
    instance = _inputs(src) if not (src / 'instance.owl.ttl').exists() else str(src / 'instance.owl.ttl')
    args = [instance, '-s', str(src / 'shacl.ttl'), '-m', str(src / 'instances.jsonld'),
            '-c', str(src / 'context.jsonld'), '-n', 'opcua-test', '-o', str(out)]
    if SEMFORGE:
        args += ['--semforge', SEMFORGE]
    return owl2kms.main(owl2kms.parse_args(args + list(extra)))


def test_none(tmp_path):
    """None: no shape of a rule set, no assembledFrom, today's layout -- and no SDK needed."""
    out = tmp_path / 'pkg'
    assert _owl2kms(tmp_path / 'src', out, '--rulesets', 'none', '--semforge', '/nonexistent/semforge') == 0
    assert (out / 'shacl.ttl').is_file() and not (out / 'shacl').exists()
    assert 'assembledFrom' not in (out / 'kms.yaml').read_text()


def test_unknown_abbreviation_writes_nothing(tmp_path, capsys):
    out = tmp_path / 'pkg'
    assert _owl2kms(tmp_path / 'src', out, '--rulesets', 'core,foo') == 1
    assert 'foo' in capsys.readouterr().err and not out.exists()


def test_no_rule_set_found_keeps_the_layout(tmp_path, capsys):
    """A package whose core ontology records another major version holds no
    rule set: today's layout, a warning, and no SDK needed."""
    src = tmp_path / 'src'
    _inputs(src, core_version='2.00.00')
    out = tmp_path / 'pkg'
    assert _owl2kms(src, out, '--semforge', '/nonexistent/semforge') == 0
    captured = capsys.readouterr()
    assert '2.00.00' in captured.err and 'left out' in captured.err
    assert 'Rule sets held: none' in captured.out
    assert (out / 'shacl.ttl').is_file()


def test_the_sdk_missing_is_named(tmp_path, capsys):
    out = tmp_path / 'pkg'
    assert _owl2kms(tmp_path / 'src', out, '--semforge', '/nonexistent/semforge') == 1
    assert '--rulesets none' in capsys.readouterr().err and not out.exists()


@needs_sdk
def test_the_package_holds_the_core_rule_set(tmp_path, capsys):
    """Pump example / Pump package with the core rule set / Origins with rule sets, on a tiny model."""
    out = tmp_path / 'pkg'
    assert _owl2kms(tmp_path / 'src', out) == 0
    captured = capsys.readouterr()
    assert 'Rule sets held: uarules-core 1.0.0' in captured.out
    assert f'Note: {DI} has no rule set' in captured.out
    shapes = sorted(os.path.basename(p) for p in glob.glob(str(out / 'shacl' / '*.ttl')))
    assert shapes == ['opcua-test--shacl.ttl', 'uarules-core--eurange.ttl']
    assert not (out / 'shacl.ttl').exists()
    text = (out / 'kms.yaml').read_text()
    descriptor = yaml.safe_load(text)
    assert descriptor['format'] == 1 and 'components' not in descriptor
    [component] = descriptor['assembledFrom']['components']
    assert component['name'] == 'uarules-core' and component['version'] == '1.0.0'
    assert component['digest'].startswith('sha256:')
    # The origins of the generated layer's knowledge, under their assembled names.
    assert '# Written by owl2kms.py with the rule sets uarules-core 1.0.0.' in text
    assert '#   knowledge/opcua-test--core.owl.ttl <- core.owl.ttl' in text
    assert '#   knowledge/opcua-test--instance.owl.ttl <- instance.owl.ttl' in text
    assert 'file:' not in text and str(tmp_path) not in text
    verified = subprocess.run(SEMFORGE.split() + ['verify', str(out)], capture_output=True,
                              text=True, check=False)  # nosec B603
    assert verified.returncode == 0, verified.stdout + verified.stderr


@needs_sdk
def test_two_builds_give_one_digest(tmp_path):
    """Reproducible: the same inputs give the same assembled package."""
    src = tmp_path / 'src'
    assert _owl2kms(src, tmp_path / 'a') == 0 and _owl2kms(src, tmp_path / 'b') == 0
    digests = []
    for name in ('a', 'b'):
        done = subprocess.run(SEMFORGE.split() + ['verify', str(tmp_path / name)], capture_output=True,
                              text=True, check=False)  # nosec B603
        digests.append([line for line in done.stdout.splitlines() if 'sha256:' in line])
    assert digests[0] and digests[0] == digests[1]


CHECK = os.path.join(os.path.dirname(__file__), 'kms-packages', 'check_pumps_rulesets.py')


def _check(package):
    return subprocess.run([sys.executable, CHECK, str(package)], capture_output=True, text=True,
                          check=False)  # nosec B603


def test_rule_set_missing(tmp_path):
    """Rule set missing: the package check fails on a --rulesets none build, naming the package and uarules-core."""
    out = tmp_path / 'opcua-pumps'
    assert _owl2kms(tmp_path / 'src', out, '--rulesets', 'none') == 0
    done = _check(out)
    assert done.returncode == 1
    assert 'opcua-pumps: the shapes do not hold the rule' in done.stderr
    assert 'opcua-pumps: kms.yaml does not name the rule set uarules-core under assembledFrom' in done.stderr


@needs_sdk
def test_the_package_check_passes_with_the_rule_set(tmp_path):
    out = tmp_path / 'opcua-pumps'
    assert _owl2kms(tmp_path / 'src', out) == 0
    done = _check(out)
    assert done.returncode == 0, done.stderr


@needs_sdk
def test_something_new_about_the_specifications_terms_is_reported(tmp_path):
    """Nothing new about the specification's terms: a triple the rule set states about a core term that the
    generated core ontology lacks fails the package check, naming it."""
    src = tmp_path / 'src'
    _inputs(src)
    core = src / 'core.owl.ttl'
    core.write_text('\n'.join(line for line in core.read_text().splitlines() if 'hasEURange' not in line) + '\n')
    out = tmp_path / 'opcua-pumps'
    assert _owl2kms(src, out) == 0
    done = _check(out)
    assert done.returncode == 1 and 'hasEURange' in done.stderr and 'does not' in done.stderr


def _ruleset_1_1(tmp_path):
    """A catalogue whose core rule set is 1.1.0 and adds the rule EURangeCopy."""
    [entry] = rulesets.load_catalog()
    copy = tmp_path / 'rulesets' / 'core'
    shutil.copytree(entry.path, copy)
    descriptor = copy / 'kms.yaml'
    descriptor.write_text(descriptor.read_text().replace('version: 1.0.0', 'version: 1.1.0'))
    rule = (copy / 'shacl' / 'eurange.ttl').read_text()
    (copy / 'shacl' / 'eurange_copy.ttl').write_text(rule.replace('uarules:EURange ', 'uarules:EURangeCopy '))
    catalog = tmp_path / 'rulesets' / 'catalog.yaml'
    catalog.write_text(yaml.safe_dump({'rulesets': [
        {'namespace': CORE, 'ruleset': 'core', 'version': '1.1.0', 'supports': ['1.05']}]}))
    return str(catalog)


def _sdk(*args):
    return subprocess.run(SEMFORGE.split() + list(args), capture_output=True, text=True,
                          check=False)  # nosec B603


@needs_sdk
def test_rule_set_updated_and_same_version(tmp_path):
    """Rule set updated: rebuilt with uarules-core 1.1.0 as 0.2.0 the update is taken and names the rule it adds.
    Same version: rebuilt with 1.1.0 and kept at 0.1.0, the update is refused."""
    src = tmp_path / 'src'
    assert _owl2kms(src, tmp_path / 'v010') == 0
    consumer = tmp_path / 'consumer'
    done = _sdk('component', 'add', str(tmp_path / 'v010'), '--to', str(consumer))
    assert done.returncode == 0, done.stdout + done.stderr
    catalog = _ruleset_1_1(tmp_path)
    assert _owl2kms(src, tmp_path / 'v020', '--catalog', catalog, '-v', '0.2.0') == 0
    assert _owl2kms(src, tmp_path / 'same', '--catalog', catalog) == 0

    same = _sdk('component', 'update', 'opcua-test', str(tmp_path / 'same'), '--in', str(consumer))
    assert same.returncode != 0 and 'opcua-test' in same.stdout + same.stderr

    updated = _sdk('component', 'update', 'opcua-test', str(tmp_path / 'v020'), '--in', str(consumer))
    assert updated.returncode == 0, updated.stdout + updated.stderr
    assert 'EURangeCopy' in updated.stdout + updated.stderr
    assert 'version: 0.2.0' in (consumer / 'kms.yaml').read_text()


@needs_sdk
def test_the_package_as_a_component(tmp_path):
    """The package as a component: a format-2 package declaring it verifies."""
    out = tmp_path / 'pkg'
    assert _owl2kms(tmp_path / 'src', out) == 0
    consumer = tmp_path / 'consumer'
    done = subprocess.run(SEMFORGE.split() + ['component', 'add', str(out), '--to', str(consumer)],
                          capture_output=True, text=True, check=False)  # nosec B603
    assert done.returncode == 0, done.stdout + done.stderr
    done = subprocess.run(SEMFORGE.split() + ['verify', str(consumer)], capture_output=True, text=True,
                          check=False)  # nosec B603
    assert done.returncode == 0, done.stdout + done.stderr
