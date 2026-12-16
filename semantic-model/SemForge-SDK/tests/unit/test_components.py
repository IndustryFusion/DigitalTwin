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

"""Components (PoC): a package built on other packages, vendored read-only,
with overrides that replace a component's constraint (package/components.py).

The component in these tests is kms/example, packed once.
"""

import json
import os
import shutil

import pytest
from click.testing import CliRunner
from rdflib import Literal, URIRef
from rdflib.namespace import SH, XSD

from semforge.cli import cli
from semforge.errors import PackageError
from semforge.package import components as comp
from semforge.package import component_ops as ops
from semforge.package import load
from semforge.package.archive import pack
from semforge.package.assemble import assemble
from semforge.package.conformance import check
from semforge.package.discover import find

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'kms', 'example'))

SHACL = 'https://industryfusion.github.io/contexts/example/v0/base_shacl/'
ENTITIES = 'https://industryfusion.github.io/contexts/example/v0/base_entities/'
NGSILD = 'https://uri.etsi.org/ngsi-ld/'

OWN_SHAPE = f"""@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ngsild: <{NGSILD}> .
@prefix iffBaseEntities: <{ENTITIES}> .
@prefix plant: <https://example.org/plant/shacl/> .

plant:FilterStrengthFloor a sh:NodeShape ;
    sh:targetClass iffBaseEntities:Filter ;
    sh:property [ sh:path iffBaseEntities:hasStrength ;
        sh:property [ sh:path ngsild:hasValue ; sh:minInclusive 10.0 ] ] .
"""


def _copy_example(target, version='1.0.0', edit=None, model=None):
    shutil.copytree(EXAMPLE, target, symlinks=False,
                    ignore=shutil.ignore_patterns('.kms', '.semforge'))
    descriptor = os.path.join(target, 'kms.yaml')
    with open(descriptor, encoding='utf-8') as handle:
        text = handle.read().replace('version: 1.0.0', f'version: {version}')
    with open(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(text)
    if edit:
        shapes = os.path.join(target, 'shacl.ttl')
        with open(shapes, encoding='utf-8') as handle:
            text = edit(handle.read())
        with open(shapes, 'w', encoding='utf-8') as handle:
            handle.write(text)
    if model:
        where = os.path.join(target, 'model-instance.jsonld')
        with open(where, encoding='utf-8') as handle:
            document = model(json.load(handle))
        with open(where, 'w', encoding='utf-8') as handle:
            json.dump(document, handle, indent=2)
    return target


@pytest.fixture(scope='module')
def archives(tmp_path_factory):
    """example 1.0.0 as kms/example is, and a 1.1.0 that raised a maximum
    and lost a node shape."""
    here = tmp_path_factory.mktemp('archives')
    first = pack(_copy_example(str(here / 'v1')), output=str(here / 'example-1.0.0.kms.zip'))

    def edit(text):
        text = text.replace('sh:maxInclusive 100.0 ;', 'sh:maxInclusive 110.0 ;', 1)
        start = text.index('iffBaseShacl:CartridgeShape a sh:NodeShape')
        end = text.index('iffBaseShacl:CutterShape a sh:NodeShape')
        return text[:start] + text[end:]
    second = pack(_copy_example(str(here / 'v2'), '1.1.0', edit),
                  output=str(here / 'example-1.1.0.kms.zip'))
    return first, second


@pytest.fixture(scope='module')
def versions(tmp_path_factory, archives):
    """{version: archive} around 1.0.0: a clean patch, a minor that lost an
    entity, a new major, an older one, and 1.0.0 again with other content."""
    here = tmp_path_factory.mktemp('versions')

    def tweak(text):
        return text.replace('sh:maxInclusive 100.0 ;', 'sh:maxInclusive 105.0 ;', 1)

    def without_cutter(document):
        return [e for e in document if e.get('id') != 'urn:cutter:1']

    made = {'1.0.0': archives[0], '1.1.0': archives[1]}
    for version, edit, model in (('1.0.1', tweak, None), ('1.2.0', None, without_cutter),
                                 ('2.0.0', None, None), ('0.9.0', None, None),
                                 ('1.0.0x', tweak, None)):
        number = version.rstrip('x')
        tree = _copy_example(str(here / version), number, edit, model)
        made[version] = pack(tree, output=str(here / f'example-{version}.kms.zip'))
    return made


@pytest.fixture
def plant(tmp_path, archives):
    root = str(tmp_path / 'plant')
    ops.add(root, archives[0].path)
    with open(os.path.join(root, 'shacl.ttl'), 'w', encoding='utf-8') as handle:
        handle.write(OWN_SHAPE)
    return root


def _max_inclusive(package, shape='FilterShape', attribute='hasStrength'):
    graph = package.shapes
    values = []
    for prop in graph.objects(URIRef(SHACL + shape), SH.property):
        if (prop, SH.path, URIRef(ENTITIES + attribute)) in graph:
            for nested in graph.objects(prop, SH.property):
                values.extend(graph.objects(nested, SH.maxInclusive))
    return values


# -- adding and loading ------------------------------------------------------

def test_add_vendors_the_archive_and_makes_the_own_layer(tmp_path, archives):
    root = str(tmp_path / 'plant')
    component, made = ops.add(root, archives[0].path)
    assert component.name == 'example' and component.digest == archives[0].digest
    assert os.path.isfile(os.path.join(root, 'components', 'example-1.0.0.kms.zip'))
    assert set(made) == {'kms.yaml', 'knowledge.ttl', 'shacl.ttl', 'model-instance.jsonld'}
    with open(os.path.join(root, 'kms.yaml'), encoding='utf-8') as handle:
        text = handle.read()
    assert 'format: 2' in text and archives[0].digest in text
    report = check(root)
    assert report.ok, report.problems
    assert 'components/example-1.0.0.kms.zip' in report.members


def test_adding_the_same_component_twice_is_refused(plant, archives):
    with pytest.raises(PackageError, match='already a component'):
        ops.add(plant, archives[0].path)


def test_the_package_reads_the_union_and_writes_its_own_files(plant):
    package = load(plant)
    assert [c.name for c in package.components] == ['example']
    shapes = package.files('shapes')
    assert len(shapes) == 2
    assert package.component_of(shapes[0]) is not None       # the component first
    assert package.component_of(shapes[1]) is None
    assert package.sources['shapes'] == os.path.join(plant, 'shacl.ttl')
    assert (URIRef(SHACL + 'FilterShape'), None, None) in package.shapes
    assert (URIRef('https://example.org/plant/shacl/FilterStrengthFloor'), None, None) \
        in package.shapes
    assert len(package.model) > 0                             # the component's model too


def test_component_files_are_read_only(plant):
    from semforge.cooked.tree import _write_verified

    package = load(plant)
    component_shapes = package.files('shapes')[0]
    assert not os.access(component_shapes, os.W_OK)
    with pytest.raises(PackageError, match='belongs to the component example'):
        _write_verified(component_shapes, OWN_SHAPE)


def test_a_component_file_belongs_to_the_package_above_it(plant):
    package = load(plant)
    found, _ = find(package.files('shapes')[0])
    assert found == plant


# -- the pin -----------------------------------------------------------------

def test_a_digest_other_than_the_pin_is_refused(plant):
    descriptor = os.path.join(plant, 'kms.yaml')
    with open(descriptor, encoding='utf-8') as handle:
        text = handle.read()
    digest = comp.declared(plant)[0][0].digest
    with open(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(text.replace(digest, 'sha256:' + '0' * 64))
    shutil.rmtree(os.path.join(plant, '.semforge'), ignore_errors=True)
    report = check(plant)
    assert any('kms.yaml pins' in p.message for p in report.problems)
    with pytest.raises(PackageError):
        load(plant)


def test_components_need_format_2(plant):
    descriptor = os.path.join(plant, 'kms.yaml')
    with open(descriptor, encoding='utf-8') as handle:
        text = handle.read()
    with open(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(text.replace('format: 2', 'format: 1'))
    assert any('components need format 2' in p.message for p in check(plant).problems)


def test_a_component_outside_the_package_is_refused(plant):
    descriptor = os.path.join(plant, 'kms.yaml')
    with open(descriptor, encoding='utf-8') as handle:
        text = handle.read()
    with open(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(text.replace('source: components/', 'source: ../components/'))
    assert any('leaves the package root' in p.message for p in check(plant).problems)


# -- overrides ---------------------------------------------------------------

def test_an_override_replaces_the_component_value(plant):
    applied = ops.add_override(plant, 'iffBaseShacl:FilterShape',
                               'iffBaseEntities:hasStrength', 'sh:maxInclusive', 120)
    assert applied.matched == 1 and applied.before == ['100.0']
    package = load(plant)
    assert _max_inclusive(package) == [Literal('120.0', datatype=XSD.decimal)]   # as 100.0 was
    assert package.overrides[0].matched == 1
    # The component's verified tree is untouched; what is read is the copy.
    with open(package.files('shapes')[0], encoding='utf-8') as handle:
        assert 'sh:maxInclusive 120.0' in handle.read()
    pristine = os.path.join(comp.cache_dir(plant, package.components[0]), 'shacl.ttl')
    with open(pristine, encoding='utf-8') as handle:
        assert 'sh:maxInclusive 120.0' not in handle.read()
    assert check(plant).ok


def test_the_page_shows_the_replaced_value(plant):
    from semforge.cooked.typepage import build_type_page

    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    page = build_type_page(load(plant), ENTITIES + 'Filter')
    text = json.dumps(page, default=lambda o: getattr(o, '__dict__', str(o)))
    assert '120.0' in text and '100.0' not in text


def test_an_override_matching_nothing_is_refused(plant):
    with pytest.raises(PackageError, match='matches nothing'):
        ops.add_override(plant, 'iffBaseShacl:NoSuchShape', 'iffBaseEntities:hasStrength',
                         'sh:maxInclusive', 1)
    assert 'overrides' not in comp._descriptor(plant)


def test_the_same_target_again_replaces_the_override(plant):
    for value in (120, 130):
        ops.add_override(plant, 'iffBaseShacl:FilterShape',
                         ['iffBaseEntities:hasStrength', 'ngsild:hasValue'],
                         'sh:maxInclusive', value)
    overrides = comp.declared(plant)[1]
    assert len(overrides) == 1 and overrides[0].value == 130


def test_remove_and_deactivate(plant):
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:minInclusive', remove_=True)
    ops.add_override(plant, 'iffBaseShacl:CutterShape', deactivate=True)
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasCartridge',
                     deactivate=True)
    package = load(plant)
    assert all(a.matched for a in package.overrides)
    graph = package.shapes
    assert (URIRef(SHACL + 'CutterShape'), SH.deactivated, Literal(True)) in graph
    cartridge = [p for p in graph.objects(URIRef(SHACL + 'FilterShape'), SH.property)
                 if (p, SH.path, URIRef(ENTITIES + 'hasCartridge')) in graph]
    assert all((p, SH.deactivated, Literal(True)) in graph for p in cartridge)
    strength = [n for p in graph.objects(URIRef(SHACL + 'FilterShape'), SH.property)
                if (p, SH.path, URIRef(ENTITIES + 'hasStrength')) in graph
                for n in graph.objects(p, SH.property)]
    assert strength and not any(list(graph.objects(n, SH.minInclusive)) for n in strength)
    gone = ops.remove_override(plant, 0)
    assert gone.remove and len(comp.declared(plant)[1]) == 2


def test_an_override_that_stops_matching_fails_the_check(plant):
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    descriptor = os.path.join(plant, 'kms.yaml')
    with open(descriptor, encoding='utf-8') as handle:
        text = handle.read()
    with open(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(text.replace('shape: iffBaseShacl:FilterShape', 'shape: iffBaseShacl:Gone'))
    assert any('matches nothing' in p.message for p in check(plant).problems)


@pytest.mark.parametrize('raw, before, written', [
    (120, '100.0', '120.0'), (120, '100', '120'), (1.5, '1', '1.5'),
    (7, '"5"^^xsd:integer', '"7"^^xsd:integer'), ('ex:b', 'ex:a', 'ex:b'), (True, 'false', 'true'),
])
def test_a_replacing_value_is_written_like_the_one_it_replaces(raw, before, written):
    assert comp._turtle(raw, before) == written


# -- the editor ---------------------------------------------------------------

def _component_model(plant):
    package = load(plant)
    return package, next(p for p in package.files('model') if package.component_of(p))


# -- coverage ----------------------------------------------------------------

def test_coverage_counts_the_own_constraints(plant):
    from semforge.sanity import known_constraints

    package = load(plant)
    every = known_constraints(package)
    own = ops.own_constraints(package, every)
    assert own and len(own) < len(every)
    assert all(ref.startswith('plant:') or 'FilterStrengthFloor' in ref for ref in own)


# -- assembling ----------------------------------------------------------------

def test_assemble_writes_a_plain_package(plant, tmp_path):
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    out = str(tmp_path / 'flat')
    result = assemble(plant, out)
    report = check(out)
    assert report.ok, report.problems
    assert comp._descriptor(out)['format'] == 1
    assert comp._descriptor(out)['assembledFrom']['components'][0]['name'] == 'example'
    assert report.roles['shacl'] == ['shacl/example--shacl.ttl', 'shacl/plant--shacl.ttl']
    with open(os.path.join(out, 'shacl', 'example--shacl.ttl'), encoding='utf-8') as handle:
        assert 'sh:maxInclusive 120.0' in handle.read()
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        entities = json.load(handle)
    assert entities and all('@context' in e for e in entities)
    assert result.overrides[0].matched == 1
    flat = load(out)
    assert not flat.components and _max_inclusive(flat) == _max_inclusive(load(plant))


def test_assemble_can_carry_the_context_inline(plant, tmp_path):
    """shacl2flink fetches the context an entity names; inline, nothing has to
    be served first."""
    out = str(tmp_path / 'flat')
    assemble(plant, out, inline_context=True)
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        entities = json.load(handle)
    with open(os.path.join(out, 'context.jsonld'), encoding='utf-8') as handle:
        context = json.load(handle)['@context']
    assert entities and all(e['@context'] == context for e in entities)
    assert comp._descriptor(out)['assembledFrom']['context'] == 'inline'
    assert check(out).ok and len(load(out).model) > 0


# -- updating ------------------------------------------------------------------

def test_update_reports_what_the_new_version_does_here(plant, archives):
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    with open(os.path.join(plant, 'shacl.ttl'), 'a', encoding='utf-8') as handle:
        handle.write('plant:Extra a sh:NodeShape ; sh:node '
                     '<https://industryfusion.github.io/contexts/example/v0/base_shacl/'
                     'CartridgeShape> .\n')
    # What breaks refuses the update, with the report; nothing is replaced.
    report = ops.update(plant, 'example', archives[1].path)
    assert (report.old_version, report.new_version, report.step) == ('1.0.0', '1.1.0', 'minor')
    assert any('from 100.0 to 110.0' in line for line in report.stale)
    assert any('CartridgeShape' in line and 'sh:node' in line for line in report.dangling)
    assert any(c.kind == 'shape-removed' for c in report.changes)
    assert not report.applied and comp.declared(plant)[0][0].version == '1.0.0'
    # Taken anyway only when said so.
    report = ops.update(plant, 'example', archives[1].path, force=True)
    assert report.applied
    declared = comp.declared(plant)[0][0]
    assert declared.version == '1.1.0' and declared.digest == archives[1].digest
    assert os.listdir(os.path.join(plant, 'components')) == ['example-1.1.0.kms.zip']
    package = load(plant)
    assert package.overrides[0].before == ['110.0']
    cached = os.listdir(os.path.join(plant, '.semforge', 'components'))
    assert all(name.startswith(f'example-{archives[1].digest[7:23]}') for name in cached)


def test_a_patch_that_fits_is_taken(plant, versions):
    report = ops.update(plant, 'example', versions['1.0.1'].path)
    assert report.step == 'patch' and report.applied and not report.breaks
    assert report.regressions == []
    assert comp.declared(plant)[0][0].version == '1.0.1'


def test_only_a_newer_version_of_the_same_package_is_an_update(plant, versions, tmp_path):
    same = ops.update(plant, 'example', versions['1.0.0x'].path)
    assert same.step == 'same' and 'needs a new version' in same.refused and not same.applied
    # 0.9.0 is older AND another major line: another model, refused as such.
    older_major = ops.update(plant, 'example', versions['0.9.0'].path)
    assert older_major.step == 'older' and 'new model' in older_major.refused
    assert older_major.offer == 'switch'
    major = ops.update(plant, 'example', versions['2.0.0'].path)
    assert major.step == 'major' and 'new model' in major.refused
    assert comp.declared(plant)[0][0].version == '1.0.0'
    other = _copy_example(str(tmp_path / 'other'))
    with open(os.path.join(other, 'kms.yaml'), encoding='utf-8') as handle:
        renamed = handle.read().replace('name: example', 'name: other')
    with open(os.path.join(other, 'kms.yaml'), 'w', encoding='utf-8') as handle:
        handle.write(renamed)
    with pytest.raises(PackageError, match='same package'):
        ops.update(plant, 'example', other)


def test_a_downgrade_is_said(plant, versions):
    assert ops.update(plant, 'example', versions['1.0.1'].path).applied
    older = ops.update(plant, 'example', versions['1.0.0'].path)
    assert older.step == 'older' and '--downgrade' in older.refused and not older.applied
    assert older.offer == 'downgrade'
    report = ops.update(plant, 'example', versions['1.0.0'].path, downgrade=True)
    assert report.applied and comp.declared(plant)[0][0].version == '1.0.0'
    assert 'not older' in ops.update(plant, 'example', versions['1.0.1'].path,
                                     downgrade=True).refused


def test_another_major_is_switched_to(plant, versions):
    with pytest.raises(PackageError, match='one major of a model at a time'):
        ops.add(plant, versions['2.0.0'].path)
    assert 'not a switch' in ops.switch(plant, 'example', versions['1.0.1'].path).refused
    checked = ops.switch(plant, 'example', versions['2.0.0'].path, check_only=True)
    assert checked.step == 'major' and not checked.applied and not checked.refused
    report = ops.switch(plant, 'example', versions['2.0.0'].path)
    assert report.applied and comp.declared(plant)[0][0].version == '2.0.0'
    assert ops.identity('example', '2.0.0') == 'example@2'


def test_the_own_layer_is_checked_against_the_new_version(plant, versions):
    """What the package adds -- an entity it extends, a SPARQL rule naming a
    component's shape -- is checked against the new version."""
    with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'@context': 'https://industryfusion.github.io/contexts/staging/example/'
                                'v0.2/context.jsonld',
                    'id': 'urn:cutter:1', 'type': 'iffBaseEntities:Machine',
                    'iffBaseEntities:hasStrength': {'type': 'Property', 'value': 7}}], handle)
    with open(os.path.join(plant, 'shacl.ttl'), 'a', encoding='utf-8') as handle:
        handle.write(f"""
<{SHACL}CutterShape> sh:sparql [ a sh:SPARQLConstraint ;
    sh:message "Uses the cartridge shape" ;
    sh:select \"\"\"PREFIX iffBaseShacl: <{SHACL}>
SELECT $this WHERE {{ $this a iffBaseShacl:CartridgeShape }}\"\"\" ] .
""")
    cartridge = ops.update(plant, 'example', versions['1.1.0'].path, check_only=True)
    assert any('CartridgeShape' in line for line in cartridge.broken_rules)
    gone = ops.update(plant, 'example', versions['1.2.0'].path)
    assert not gone.applied
    assert any(line.startswith('urn:cutter:1') for line in gone.broken_entities)


def test_assemble_joins_an_entity_the_package_extends(plant, tmp_path):
    """The package's own entity of a component entity's id is one entity in
    the assembled model: a broker creates an entity once."""
    with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'id': 'urn:cutter:1', 'type': 'iffBaseEntities:Machine',
                    'iffBaseEntities:hasStrength': {'type': 'Property', 'value': 7}}], handle)
    out = str(tmp_path / 'flat')
    assemble(plant, out)
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        entities = [e for e in json.load(handle) if e.get('id') == 'urn:cutter:1']
    assert len(entities) == 1
    assert {'iffBaseEntities:hasState', 'iffBaseEntities:hasStrength'} <= set(entities[0])


def test_remove_drops_the_component(plant):
    found = ops.remove(plant, 'example')
    assert found.name == 'example'
    assert not os.listdir(os.path.join(plant, 'components'))
    assert not comp.declared(plant)[0]


# -- the command line ----------------------------------------------------------

def test_the_commands(tmp_path, archives):
    runner = CliRunner()
    root = str(tmp_path / 'plant')
    out = runner.invoke(cli, ['component', 'add', archives[0].path, '--to', root])
    assert out.exit_code == 0, out.output
    out = runner.invoke(cli, ['override', 'iffBaseShacl:FilterShape', '--path',
                              'iffBaseEntities:hasStrength', '--constraint',
                              'sh:maxInclusive', '--value', '120', '--in', root])
    assert out.exit_code == 0 and 'was 100.0' in out.output, out.output
    out = runner.invoke(cli, ['component', 'list', root])
    assert 'example 1.0.0' in out.output and 'replaces 100.0' in out.output
    out = runner.invoke(cli, ['test', '--with-components', root])
    assert 'report-only' in out.output, out.output
    out = runner.invoke(cli, ['assemble', root, '-o', str(tmp_path / 'flat')])
    assert out.exit_code == 0 and 'assembled' in out.output, out.output
    out = runner.invoke(cli, ['component', 'update', 'example', archives[1].path, '--in', root])
    assert out.exit_code == 1 and 'override(s) to review' in out.output, out.output
    assert 'not replaced' in out.output
    out = runner.invoke(cli, ['component', 'update', 'example', archives[1].path, '--in', root,
                              '--force'])
    assert out.exit_code == 1 and 'replaced: example 1.1.0' in out.output, out.output
    out = runner.invoke(cli, ['override', 'x', '--drop', '0', '--in', root])
    assert out.exit_code == 0 and 'removed override' in out.output, out.output
    out = runner.invoke(cli, ['component', 'remove', 'example', '--in', root])
    assert out.exit_code == 0, out.output


OPCUA_LIKE = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ngsi-ld: <https://uri.etsi.org/ngsi-ld/> .
@prefix pumps: <http://opcfoundation.org/UA/Pumps/> .
@prefix shacl: <http://demo.machine/shacl/> .

shacl:DriveShape a sh:NodeShape ;
    sh:property [ sh:minCount 0 ;
            sh:path pumps:hasMotorTemperature ;
            sh:property [ sh:minCount 0 ; sh:path pumps:hasKindOfQuantity ] ,
                [ sh:minCount 1 ; sh:maxInclusive 90.0 ; sh:path ngsi-ld:hasValue ] ] .
"""


def test_an_attribute_override_leaves_its_sub_properties_alone():
    """The OPC UA tools nest an attribute's OPC UA Properties beneath it: an
    override naming the attribute must not reach them."""
    on_attribute = comp.Override(shape='shacl:DriveShape', path='pumps:hasMotorTemperature',
                                 constraint='sh:minCount', value=1)
    on_value = comp.Override(shape='shacl:DriveShape', path='pumps:hasMotorTemperature',
                             constraint='sh:maxInclusive', value=95)
    text, results = comp.apply_to_text(OPCUA_LIKE, [on_attribute, on_value])
    assert results == [(1, ['0']), (1, ['90.0'])]
    assert 'sh:minCount 1 ;\n            sh:path pumps:hasMotorTemperature' in text
    assert '[ sh:minCount 0 ; sh:path pumps:hasKindOfQuantity ]' in text
    assert 'sh:maxInclusive 95.0' in text
    chain = comp.Override(shape='shacl:DriveShape',
                          path=['pumps:hasMotorTemperature', 'pumps:hasKindOfQuantity'],
                          constraint='sh:minCount', value=1)
    text, results = comp.apply_to_text(OPCUA_LIKE, [chain])
    assert results == [(1, ['0'])]
    assert '[ sh:minCount 1 ; sh:path pumps:hasKindOfQuantity ]' in text


MULTI_STATEMENT_SHAPE = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demoEntities: <http://demo.machine/entities/> .
@prefix demoShacl: <http://demo.machine/shacl/> .

demoShacl:MachineShape a sh:NodeShape ;
    sh:property [ sh:path demoEntities:hasTemperature ;
            sh:maxCount 1 ] .

demoShacl:MachineShape sh:property [ sh:path demoEntities:hasPressure ;
        sh:maxCount 1 ] .
"""


def test_an_override_matches_a_shape_written_in_several_statements():
    """An override finds constraints in any statement declaring the shape,
    and shape-level deactivation is written only once (#1441)."""
    on_temp = comp.Override(shape='demoShacl:MachineShape',
                            path='demoEntities:hasTemperature',
                            constraint='sh:maxCount', value=2)
    on_press = comp.Override(shape='demoShacl:MachineShape',
                             path='demoEntities:hasPressure',
                             constraint='sh:maxCount', value=3)
    text, results = comp.apply_to_text(MULTI_STATEMENT_SHAPE, [on_temp, on_press])
    assert results == [(1, ['1']), (1, ['1'])]
    assert 'sh:path demoEntities:hasTemperature ;\n            sh:maxCount 2' in text
    assert 'sh:path demoEntities:hasPressure ;\n        sh:maxCount 3' in text

    deact_prop = comp.Override(shape='demoShacl:MachineShape',
                               path='demoEntities:hasTemperature',
                               deactivate=True)
    text, results = comp.apply_to_text(MULTI_STATEMENT_SHAPE, [deact_prop])
    assert results == [(1, [])]
    assert text.count('sh:deactivated true') == 1

    deact_shape = comp.Override(shape='demoShacl:MachineShape', deactivate=True)
    text, results = comp.apply_to_text(MULTI_STATEMENT_SHAPE, [deact_shape])
    assert results == [(1, [])]
    assert text.count('sh:deactivated true') == 1


# -- end to end: the assembled package through shacl2flink ----------------------

SHACL2FLINK = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'shacl2flink'))


def test_an_assembled_package_compiles_and_agrees(plant, tmp_path):
    """A package built on kms/example, with an override and a rule of its own,
    assembled and compiled by shacl2flink: the SQL's verdicts agree with
    SemForge's (the cross-check), as for any plain package."""
    import sys

    from semforge.target.crosscheck import available, cross_check
    from semforge.validate import validate_package

    python = os.environ.get('SEMFORGE_CROSSCHECK_PYTHON', sys.executable)
    ok, reason = available(SHACL2FLINK, python)
    if not ok:
        pytest.skip(f'the cross-check cannot run here: {reason}')
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    out = str(tmp_path / 'flat')
    assemble(plant, out)
    flat = load(out)

    def unexpected(package):
        found = cross_check(package, validate_package(package, strict=False), SHACL2FLINK,
                            python_exe=python)
        return sorted(str(d) for d in found if d.code != 'SF-XCHK-EXPECTED')

    assert unexpected(flat) == unexpected(load(EXAMPLE))
    assert _max_inclusive(flat) == _max_inclusive(load(plant))


def test_shacl2flink_builds_from_the_assembled_form(plant):
    """The Makefile assembles a package with components (assemble_kms.sh) and
    names the assembled form as KMS; the build itself is tests/components in
    shacl2flink."""
    import subprocess
    import sys

    # This SDK, however the interpreter has it installed.
    semforge = f'{sys.executable} -m semforge'
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(HERE)))
    script = os.path.join(SHACL2FLINK, 'assemble_kms.sh')
    out = subprocess.run(['bash', script, plant, semforge], capture_output=True, text=True,
                         timeout=300, env=env)
    assembled = out.stdout.strip()
    assert out.returncode == 0 and os.path.isdir(assembled), out.stderr
    try:
        assert check(assembled).ok
        with open(os.path.join(assembled, 'model-instance.jsonld'), encoding='utf-8') as handle:
            entities = json.load(handle)
        assert all(not isinstance(e['@context'], str) for e in entities)   # inline
        stamp = os.path.getmtime(os.path.join(assembled, '.assembled'))
        again = subprocess.run(['bash', script, plant, semforge], capture_output=True,
                               text=True, timeout=300, env=env)
        assert again.stdout.strip() == assembled            # unchanged: not assembled again
        assert os.path.getmtime(os.path.join(assembled, '.assembled')) == stamp
    finally:
        shutil.rmtree(assembled, ignore_errors=True)


def test_the_context_follows_the_package_setting(plant, tmp_path):
    from semforge.package.assemble import context_setting

    assert context_setting(plant) == ''
    with open(os.path.join(plant, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('\nassemble:\n  context: inline\n')
    assert context_setting(plant) == 'inline'
    out = CliRunner().invoke(cli, ['assemble', plant, '-o', str(tmp_path / 'flat')])
    assert out.exit_code == 0, out.output
    with open(tmp_path / 'flat' / 'model-instance.jsonld', encoding='utf-8') as handle:
        assert all(not isinstance(e['@context'], str) for e in json.load(handle))
    out = CliRunner().invoke(cli, ['assemble', plant, '-o', str(tmp_path / 'named'),
                                   '--context', 'published'])
    with open(tmp_path / 'named' / 'model-instance.jsonld', encoding='utf-8') as handle:
        assert all(isinstance(e['@context'], str) for e in json.load(handle))


def test_a_new_package_on_a_component_assembles(tmp_path, archives):
    """A package from `semforge new` -- its own published context and a remote
    vocabulary -- with a component: the assembled context names the
    component's first, the NGSI-LD core context once; a model written as an
    @graph keeps its entities; and assemble_and_pack writes the directory and
    its archive."""
    from semforge.package.archive import verify
    from semforge.package.assemble import assemble_and_pack
    from semforge.package.scaffold import create_package

    root = str(tmp_path / 'plant')
    os.makedirs(root)
    create_package(root, name='plant', namespace='https://example.org/plant/')
    ops.add(root, archives[0].path)
    model = os.path.join(root, 'model', 'model-instance.jsonld')
    with open(model, encoding='utf-8') as handle:
        entities = json.load(handle)
    context = entities[0]['@context']
    with open(model, 'w', encoding='utf-8') as handle:
        json.dump({'@context': context,
                   '@graph': [{k: v for k, v in e.items() if k != '@context'}
                              for e in entities]}, handle)
    assembled, packed = assemble_and_pack(root, str(tmp_path / 'out'), inline_context=False)
    assert verify(packed.path).ok
    with open(os.path.join(assembled.path, 'context.jsonld'), encoding='utf-8') as handle:
        merged = json.load(handle)['@context']
    names = [entry for entry in merged if isinstance(entry, str)]
    assert len(names) == len(set(names))
    assert 'iffBaseEntities' in json.dumps(merged) and 'plantEntities' in json.dumps(merged)
    with open(os.path.join(assembled.path, 'model-instance.jsonld'), encoding='utf-8') as handle:
        flat = json.load(handle)
    published = comp._descriptor(assembled.path)['context']['published']
    assert published == 'https://example.org/plant/context.jsonld'
    assert all(e['@context'] == published or published in e['@context'] for e in flat)
    assert len(flat) >= len(entities)
    assert comp._descriptor(assembled.path)['ngsild']['source']
    with pytest.raises(PackageError, match='exists and is not empty'):
        assemble_and_pack(root, str(tmp_path / 'out'))


def test_assemble_refuses_what_it_cannot_vouch_for(plant, tmp_path):
    out = tmp_path / 'busy'
    out.mkdir()
    (out / 'file').write_text('x')
    with pytest.raises(PackageError, match='exists and is not empty'):
        assemble(plant, str(out))
    with open(os.path.join(plant, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('\noverrides:\n  - shape: iffBaseShacl:Gone\n    deactivate: true\n')
    with pytest.raises(PackageError, match='does not verify'):
        assemble(plant, str(tmp_path / 'flat'))


def test_the_commands_say_what_went_wrong(tmp_path, archives, versions):
    """The less travelled paths of the commands: refusals, --check, switch,
    --downgrade, remove and deactivate overrides, and errors."""
    runner = CliRunner()
    root = str(tmp_path / 'plant')

    def run(*arguments):
        return runner.invoke(cli, list(arguments))

    assert run('component', 'add', archives[0].path, '--to', root).exit_code == 0
    again = run('component', 'add', archives[0].path, '--to', root)
    assert again.exit_code == 2 and 'already a component' in again.output
    assert run('component', 'list', str(tmp_path)).exit_code != 0       # no package there
    out = run('override', 'iffBaseShacl:FilterShape', '--path', 'iffBaseEntities:hasStrength',
              '--constraint', 'sh:minInclusive', '--remove', '--in', root)
    assert out.exit_code == 0 and 'removed' in out.output, out.output
    out = run('override', 'iffBaseShacl:CutterShape', '--deactivate', '--in', root)
    assert out.exit_code == 0 and 'deactivated' in out.output, out.output
    out = run('override', 'iffBaseShacl:Gone', '--deactivate', '--in', root)
    assert out.exit_code == 2 and 'matches nothing' in out.output
    out = run('component', 'list', root)
    assert '2 override(s)' in out.output and 'verified' in out.output
    out = run('component', 'update', 'example', versions['1.0.1'].path, '--in', root, '--check')
    assert out.exit_code == 0 and 'not replaced: --check' in out.output, out.output
    out = run('component', 'update', 'example', versions['2.0.0'].path, '--in', root)
    assert out.exit_code == 2 and 'new model' in out.output
    out = run('component', 'update', 'example', versions['1.0.1'].path, '--in', root)
    assert out.exit_code == 0 and 'replaced: example 1.0.1' in out.output, out.output
    out = run('component', 'update', 'example', versions['1.0.1'].path, '--in', root)
    assert 'already the component' in out.output
    out = run('component', 'update', 'example', archives[0].path, '--in', root, '--downgrade')
    assert out.exit_code == 0 and 'replaced: example 1.0.0' in out.output, out.output
    out = run('component', 'switch', 'example', versions['2.0.0'].path, '--in', root, '--check')
    assert out.exit_code == 0 and '(major)' in out.output, out.output
    out = run('component', 'switch', 'example', versions['2.0.0'].path, '--in', root)
    assert out.exit_code == 0 and 'replaced: example 2.0.0' in out.output, out.output
    out = run('component', 'update', 'nothing', versions['2.0.0'].path, '--in', root)
    assert out.exit_code == 2 and 'is not a component' in out.output
    out = run('component', 'remove', 'nothing', '--in', root)
    assert out.exit_code == 2
    out = run('assemble', str(tmp_path / 'plant'), '-o', str(tmp_path / 'flat'), '--pack',
              '--context', 'inline')
    assert out.exit_code == 0 and 'packed' in out.output, out.output
    out = run('assemble', EXAMPLE, '-o', str(tmp_path / 'plain'))
    assert out.exit_code == 0 and 'assembled example' in out.output, out.output


def test_a_component_from_a_package_directory(tmp_path):
    """What the OPC UA tools write is a directory: it is packed on the way in."""
    generated = _copy_example(str(tmp_path / 'generated'))
    root = str(tmp_path / 'plant')
    component, made = ops.add(root, generated)
    assert component.source == 'components/example-1.0.0.kms.zip'
    assert 'kms.yaml' in made and check(root).ok


def test_components_do_not_nest(plant, tmp_path):
    """A package with components is a component only in its assembled form."""
    with pytest.raises(PackageError, match='has components itself'):
        ops.add(str(tmp_path / 'outer'), plant)
    packed = pack(plant, output=str(tmp_path / 'plant-0.1.0.kms.zip'))
    outer = str(tmp_path / 'outer2')
    os.makedirs(outer)
    with open(os.path.join(outer, 'kms.yaml'), 'w', encoding='utf-8') as handle:
        handle.write('name: outer\nversion: 0.1.0\nformat: 2\n')
    shutil.copy(packed.path, os.path.join(outer, 'plant-0.1.0.kms.zip'))
    nested = comp.Component(name='plant', version='0.1.0', digest=packed.digest,
                            source='plant-0.1.0.kms.zip')
    with pytest.raises(PackageError, match='components do not nest'):
        comp.extract(outer, nested)


def test_the_components_prefixes_are_the_packages(plant):
    from semforge.package.prefixes import names_by_namespace

    names = names_by_namespace(plant)
    assert names.get(ENTITIES) == 'iffBaseEntities'
    assert names.get(SHACL) == 'iffBaseShacl'


# -- what the review of #1280 found ----------------------------------------------

def test_an_override_kms_yaml_would_refuse_is_not_written(plant):
    with open(os.path.join(plant, 'kms.yaml'), encoding='utf-8') as handle:
        before = handle.read()
    with pytest.raises(PackageError, match='exactly one of value'):
        ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                         'sh:maxInclusive')
    with pytest.raises(PackageError, match='names no constraint'):
        ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                         value=1)
    with open(os.path.join(plant, 'kms.yaml'), encoding='utf-8') as handle:
        assert handle.read() == before
    assert load(plant).components


def test_an_override_of_another_component_does_not_stop_an_update(plant):
    """An override naming what only another component's prefixes name is not
    this component's: the update's check passes over it."""
    package = load(plant)
    shapes = package.shapes
    other = comp.Override(shape='machinery:FooShape', path='machinery:hasFoo',
                          constraint='sh:minCount', value=1)
    assert ops._stale(plant, [other], ops._copy(shapes), ops._copy(shapes)) == []


def test_an_override_whose_prefix_the_new_version_drops_is_stale(plant):
    from rdflib import Graph

    package = load(plant)
    override = comp.Override(shape='iffBaseShacl:FilterShape', deactivate=True)
    stale = ops._stale(plant, [override], ops._copy(package.shapes), Graph())
    assert len(stale) == 1 and 'matches nothing in the new version' in stale[0]


def test_a_component_needs_a_name_of_its_own(tmp_path):
    root = str(tmp_path / 'example')
    with pytest.raises(PackageError, match='name of this package itself'):
        ops.add(root, _copy_example(str(tmp_path / 'source')))
    assert not os.path.exists(os.path.join(root, 'kms.yaml'))


def test_a_nested_archive_writes_nothing(plant, tmp_path):
    packed = pack(plant, output=str(tmp_path / 'plant-0.1.0.kms.zip'))
    outer = str(tmp_path / 'outer')
    with pytest.raises(PackageError, match='components do not nest'):
        ops.add(outer, packed.path)
    assert not os.path.exists(outer)


def test_a_type_the_package_adds_is_kept(plant, tmp_path):
    with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'id': 'urn:cutter:1', 'type': 'iffBaseEntities:Cutter'}], handle)
    out = str(tmp_path / 'flat')
    assemble(plant, out)
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        cutter = next(e for e in json.load(handle) if e.get('id') == 'urn:cutter:1')
    assert cutter['type'] == ['iffBaseEntities:Machine', 'iffBaseEntities:Cutter']


@pytest.mark.parametrize('raw, before, written', [
    ('^\\d+$', '"x"', '"^\\\\d+$"'),
    ('say "hi"', '"x"', '"say \\"hi\\""'),
    ('Kessel', '"boiler"@en', '"Kessel"@en'),
    ('7', '"5"^^<http://www.w3.org/2001/XMLSchema#integer>',
     '"7"^^<http://www.w3.org/2001/XMLSchema#integer>'),
])
def test_a_replacing_string_is_a_turtle_literal(raw, before, written):
    assert comp._turtle(raw, before) == written


def test_the_copy_with_overrides_follows_the_prefixes(plant):
    override = comp.Override(shape='iffBaseShacl:FilterShape', deactivate=True)
    assert comp._overrides_key([override], {'iffBaseShacl': SHACL}) != \
        comp._overrides_key([override], {'iffBaseShacl': SHACL + 'other/'})


def test_inline_keeps_the_entitys_other_contexts(plant, tmp_path):
    published = 'https://industryfusion.github.io/contexts/staging/example/v0.2/context.jsonld'
    other = 'https://example.org/other-context.jsonld'
    with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'@context': [published, other], 'id': 'urn:own:1',
                    'type': 'iffBaseEntities:Machine'}], handle)
    out = str(tmp_path / 'flat')
    assemble(plant, out, inline_context=True)
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        own = next(e for e in json.load(handle) if e.get('id') == 'urn:own:1')
    assert published not in own['@context'] and other in own['@context']
    names = [entry for entry in own['@context'] if isinstance(entry, str)]
    assert len(names) == len(set(names))


def test_fail_on_counts_the_packages_own_constraints(plant):
    out = CliRunner().invoke(cli, ['test', plant, '--coverage', '--fail-on',
                                   'no-firing-example'])
    listed = [line for line in out.output.splitlines() if '[' in line and ']' in line
              and ('no-firing-example' in line or 'two-sided' in line
                   or 'no-conforming-example' in line)]
    # The component's constraints are tested where it is published.
    assert not any('iffBaseShacl:' in line for line in listed), listed


def test_a_deleted_file_assembles_again(plant, tmp_path):
    import subprocess
    import sys

    semforge = f'{sys.executable} -m semforge'
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(HERE)))
    script = os.path.join(SHACL2FLINK, 'assemble_kms.sh')
    extra = os.path.join(plant, 'knowledge.ttl')
    first = subprocess.run(['bash', script, plant, semforge], capture_output=True, text=True,
                           timeout=300, env=env).stdout.strip()
    try:
        stamp = os.path.join(first, '.assembled')
        with open(stamp, encoding='utf-8') as handle:
            before = handle.read()
        os.remove(os.path.join(plant, 'model-instance.jsonld'))
        with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
            handle.write('[]\n')
        os.utime(extra)
        subprocess.run(['bash', script, plant, semforge], capture_output=True, text=True,
                       timeout=300, env=env)
        with open(stamp, encoding='utf-8') as handle:
            assert handle.read() != before
    finally:
        shutil.rmtree(first, ignore_errors=True)


# -- rules added and removed, and what a component was assembled from ---------

INSTRUMENT_RANGE = """
iffBaseShacl:InstrumentRange a sh:NodeShape ;
    sh:targetClass iffBaseEntities:Filter ;
    sh:sparql [ a sh:SPARQLConstraint ;
        sh:message "never" ;
        sh:select "SELECT $this WHERE { FILTER(false) }" ] .
"""


def _without_state_value(text):
    start = text.index('iffBaseShacl:StateValueShape a sh:NodeShape')
    end = text.index('iffBaseShacl:TimestampCartridgeFromRulesShape a sh:NodeShape', start)
    return text[:start] + text[end:]


def _assembled(tree, parts):
    """Write `assembledFrom` with the components `parts` ({name: version})."""
    with open(os.path.join(tree, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('assembledFrom:\n  components:\n')
        for name, version in parts.items():
            handle.write(f'    - name: {name}\n' + (f'      version: {version}\n' if version else '') +
                         f'      digest: sha256:{"0" * 64}\n')
    return tree


def test_an_update_names_the_rules_it_adds_and_removes(plant, tmp_path):
    tree = _copy_example(str(tmp_path / 'rules'), '1.1.0',
                         lambda text: _without_state_value(text) + INSTRUMENT_RANGE)
    archive = pack(tree, output=str(tmp_path / 'example-rules-1.1.0.kms.zip'))
    report = ops.update(plant, 'example', archive.path, force=True)
    assert report.applied
    assert report.added_rules == ['iffBaseShacl:InstrumentRange']
    assert report.removed_rules == ['iffBaseShacl:StateValueShape']
    # Rules alone refuse nothing.
    assert not report.refused


def test_the_cli_says_added_rules_may_raise_alerts(plant, tmp_path):
    from click.testing import CliRunner
    from semforge.cli.main import cli

    tree = _copy_example(str(tmp_path / 'rules'), '1.0.1', lambda text: text + INSTRUMENT_RANGE)
    archive = pack(tree, output=str(tmp_path / 'example-rules-1.0.1.kms.zip'))
    result = CliRunner().invoke(cli, ['component', 'update', 'example', archive.path,
                                      '--in', plant, '--force'])
    assert '1 rule(s) added -- the update may raise alerts of them' in result.output
    assert 'iffBaseShacl:InstrumentRange' in result.output


def _assembled_plant(tmp_path, parts):
    first = _assembled(_copy_example(str(tmp_path / 'held')), parts)
    archive = pack(first, output=str(tmp_path / 'example-held-1.0.0.kms.zip'))
    root = str(tmp_path / 'consumer')
    ops.add(root, archive.path)
    return root


def _assembled_version(tmp_path, version, parts):
    tree = _assembled(_copy_example(str(tmp_path / f'new-{version}'), version), parts)
    return pack(tree, output=str(tmp_path / f'example-new-{version}.kms.zip')).path


def test_a_rule_sets_major_version_inside_a_minor_update_is_refused(tmp_path):
    root = _assembled_plant(tmp_path, {'uarules-core': '1.1.0'})
    report = ops.update(root, 'example', _assembled_version(tmp_path, '1.1.0',
                                                            {'uarules-core': '2.0.0'}))
    assert not report.applied
    assert 'uarules-core 1.1.0 -> 2.0.0' in report.refused
    assert 'needs a new major version of example' in report.refused
    assert comp.declared(root)[0][0].version == '1.0.0'
    gone = ops.update(root, 'example', _assembled_version(tmp_path, '1.2.0', {}))
    assert 'uarules-core is no longer in it' in gone.refused and not gone.applied


def test_a_rule_sets_minor_version_is_taken(tmp_path):
    root = _assembled_plant(tmp_path, {'uarules-core': '1.1.0'})
    report = ops.update(root, 'example', _assembled_version(tmp_path, '1.1.0',
                                                            {'uarules-core': '1.2.0'}))
    assert report.applied and not report.refused
    assert comp.declared(root)[0][0].version == '1.1.0'


def test_an_assembled_part_without_a_version_refuses_nothing(tmp_path):
    # no version named: no major version to compare, never a refusal of 'None'
    root = _assembled_plant(tmp_path, {'uarules-core': '1.1.0'})
    report = ops.update(root, 'example', _assembled_version(tmp_path, '1.1.0', {'uarules-core': None}))
    assert report.applied and not report.refused
    again = ops.update(root, 'example', _assembled_version(tmp_path, '1.2.0', {'uarules-core': '1.2.0'}))
    assert again.applied and not again.refused


def test_a_downgrade_across_an_assembled_major_version_says_so(tmp_path):
    held = _assembled(_copy_example(str(tmp_path / 'held'), '1.1.0'), {'uarules-core': '2.0.0'})
    root = str(tmp_path / 'consumer')
    ops.add(root, pack(held, output=str(tmp_path / 'example-held-1.1.0.kms.zip')).path)
    report = ops.update(root, 'example', _assembled_version(tmp_path, '1.0.0', {'uarules-core': '1.0.0'}),
                        downgrade=True)
    assert not report.applied
    assert 'uarules-core 2.0.0 -> 1.0.0' in report.refused
    assert 'a downgrade does not go back across a major version of what example holds' in report.refused
    assert 'not an update' not in report.refused
    assert comp.declared(root)[0][0].version == '1.1.0'


def test_a_switch_takes_a_rule_sets_major_version(tmp_path):
    root = _assembled_plant(tmp_path, {'uarules-core': '1.1.0'})
    report = ops.switch(root, 'example', _assembled_version(tmp_path, '2.0.0',
                                                            {'uarules-core': '2.0.0'}))
    assert report.applied and comp.declared(root)[0][0].version == '2.0.0'
