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

"""The SemForge editor on a package with components (semforge-sdk/components-editor)."""

import json
import os

import pytest
from rdflib import URIRef
from rdflib.namespace import SH

from semforge.errors import PackageError
from semforge.package import components as comp
from semforge.package import component_ops as ops
from semforge.package import load
from semforge.package.assemble import assemble

import test_components as base

ENTITIES, SHACL = base.ENTITIES, base.SHACL
_component_model, _copy_example = base._component_model, base._copy_example
# The fixtures of the components' tests, used here as they are.
archives, plant, versions = base.archives, base.plant, base.versions

RULE = """PREFIX iffBaseEntities: <https://industryfusion.github.io/contexts/example/v0/base_entities/>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
SELECT $this
WHERE {
    $this iffBaseEntities:hasStrength [ ngsild:hasValue ?strength ] .
    FILTER(?strength > 50)
}
"""


def test_an_edit_of_a_component_constraint_becomes_an_override(plant):
    from semforge.editor.edits import _as_override

    package = load(plant)
    done = _as_override(package, SHACL + 'WorkpieceShape',
                        ['iffBaseEntities:hasWidth', 'ngsild:hasValue'],
                        'sh:maxInclusive', '150', False)
    assert done['ok'] and 'read-only' in done['message']
    override = comp.declared(plant)[1][0]
    assert override.shape == 'iffBaseShacl:WorkpieceShape' and override.value == 150
    own = _as_override(package, 'https://example.org/plant/shacl/FilterStrengthFloor',
                       ['iffBaseEntities:hasStrength', 'ngsild:hasValue'],
                       'sh:minInclusive', '5', False)
    assert own is None                                        # the own shapes are edited


def test_a_refused_write_says_why(plant):
    from semforge.editor.protocol import _component_refusal

    path = load(plant).files('shapes')[0]
    result = _component_refusal({'ok': False,
                                 'error': f"[Errno 13] Permission denied: '{path}'"})
    assert 'belongs to the component example' in result['error']


def test_a_component_entity_cannot_be_changed_or_removed(plant):
    from semforge.cooked.examples import add_observation, remove_value, set_value
    from semforge.cooked.removeentity import remove_entity

    package, model = _component_model(plant)
    with open(model, encoding='utf-8') as handle:
        before = handle.read()
    attempts = [
        lambda: set_value(package, 'urn:filter:1',
                          ['iffBaseEntities:hasStrength', 'value'], 5, file=model),
        lambda: remove_value(package, 'urn:filter:1', ['iffBaseEntities:hasStrength'],
                             file=model),
        lambda: add_observation(package, 'urn:filter:1', ['iffBaseEntities:hasStrength'],
                                value=5, observed_at='2026-12-03T10:00:00Z', file=model),
        lambda: remove_entity(package, 'urn:filter:1', file=model),
    ]
    for attempt in attempts:
        with pytest.raises(PackageError, match='component example, which is read-only'):
            attempt()
    with open(model, encoding='utf-8') as handle:
        assert handle.read() == before


def test_adding_to_a_component_entity_writes_the_own_model(plant, tmp_path):
    from semforge.cooked.examples import add_attribute

    package, model = _component_model(plant)
    source, kind = add_attribute(package, 'urn:cutter:1', 'iffBaseEntities:hasStrength',
                                 value=7, file=model)
    own = os.path.join(plant, 'model-instance.jsonld')
    assert source == own and kind == 'Property'
    with open(own, encoding='utf-8') as handle:
        fragment = json.load(handle)[0]
    assert fragment['id'] == 'urn:cutter:1' and fragment['type'] == 'iffBaseEntities:Machine'
    assert 'iffBaseEntities:hasStrength' in fragment and '@context' in fragment
    # Its sub-attributes are the package's own; the component's attributes are not.
    with pytest.raises(PackageError, match='only be added to an attribute your package adds'):
        add_attribute(load(plant), 'urn:cutter:1', 'iffBaseEntities:hasState',
                      file=model, under=['iffBaseEntities:hasState'])
    with pytest.raises(PackageError, match='already has iffBaseEntities:hasState'):
        add_attribute(load(plant), 'urn:cutter:1', 'iffBaseEntities:hasState', value='x',
                      file=model)
    # In RDF the two are one entity; assembled, the broker gets one entity.
    out = str(tmp_path / 'flat')
    assemble(plant, out)
    with open(os.path.join(out, 'model-instance.jsonld'), encoding='utf-8') as handle:
        entities = [e for e in json.load(handle) if e.get('id') == 'urn:cutter:1']
    assert len(entities) == 1
    assert {'iffBaseEntities:hasState', 'iffBaseEntities:hasStrength'} <= set(entities[0])


def test_what_is_added_shows_on_the_component_entity(plant):
    """One entity, the component's attributes read-only, the added one editable
    and written in the own model -- in the Model tree and on the Main page."""
    from semforge.cooked.casepage import build_model_page
    from semforge.cooked.examples import add_attribute, build_suite
    from semforge.cooked.typepage import PENDING

    package, model = _component_model(plant)
    add_attribute(package, 'urn:cutter:1', 'iffBaseEntities:hasStrength', value=7, file=model)
    own = os.path.join(plant, 'model-instance.jsonld')
    package = load(plant)

    def rows(node):
        yield node
        for child in node.children:
            yield from rows(child)

    # Composed in both places: under the component and under the own model.
    cutters = [r for root in build_suite(package, verdicts=PENDING) for r in rows(root)
               if r.kind == 'entity' and r.entity == 'urn:cutter:1']
    assert sorted(c.component for c in cutters) == ['', 'example']
    for cutter in cutters:
        names = {c.attribute_path[0]: c for c in cutter.children if c.kind == 'attribute'}
        mine, theirs = names['iffBaseEntities:hasStrength'], names['iffBaseEntities:hasState']
        assert mine.file == own and mine.origin == ''
        assert theirs.file == model and theirs.origin == 'example'
        assert not any(r.editable for r in rows(theirs))
        assert any(r.editable for r in rows(mine))

    page = build_model_page(package, PENDING)
    cards = [c for f in page['files'] for c in f['cards'] if c['id'] == 'urn:cutter:1']
    assert sorted(c['file'] for c in cards) == sorted([model, own])
    for card in cards:
        assert not card.get('origin')                       # composed: not only theirs
        added = [r for r in card['attributes'] if r['term'] == 'iffBaseEntities:hasStrength']
        assert added and added[0]['file'] == own and not added[0].get('origin')
        assert added[0]['node']['file'] == own and added[0]['node']['editable']
        theirs = [r for r in card['attributes'] if r['term'] == 'iffBaseEntities:hasState']
        assert theirs and theirs[0]['origin'] == 'example'
        assert not theirs[0]['node']['editable']
    assert [c['extends'] for c in cards if c['file'] == own] == ['example']
    # A card only the component writes is read-only as a whole.
    filters = [c for f in page['files'] for c in f['cards'] if c['id'] == 'urn:filter:1']
    assert [c['origin'] for c in filters] == ['example']


def test_a_constraint_added_to_a_component_shape_is_the_packages(plant):
    """A component's property shape is a blank node: the constraint goes on a
    property shape of the package's own about the same shape IRI; changed
    later, it is edited there -- not overridden."""
    from semforge.cooked.tree import add_constraint, apply_edit
    from semforge.editor.edits import _as_override

    shape = SHACL + 'MachineShape'
    package = load(plant)
    pristine = package.files('shapes')[0]
    with open(pristine, encoding='utf-8') as handle:
        before = handle.read()
    done = add_constraint(package, shape, ['iffBaseEntities:hasState'], 'sh:maxCount', '1',
                          layer='attribute')
    own = os.path.join(plant, 'shacl.ttl')
    assert done['file'] == own and 'read-only' in done['note']
    with open(own, encoding='utf-8') as handle:
        text = handle.read()
    assert f'<{shape}> a sh:NodeShape' in text
    # As the component writes it, with the prefix that takes.
    assert 'sh:path iffBaseEntities:hasState ; sh:maxCount 1' in text
    assert f'@prefix iffBaseEntities: <{ENTITIES}> .' in text
    with open(pristine, encoding='utf-8') as handle:
        assert handle.read() == before
    # Its own constraint: an edit, written where it is.
    package = load(plant)
    assert _as_override(package, shape, ['iffBaseEntities:hasState'], 'sh:maxCount', '2',
                        False) is None
    path, _ = apply_edit(package, shape, ['iffBaseEntities:hasState'], 'sh:maxCount', '2')
    assert path == own
    with open(own, encoding='utf-8') as handle:
        assert 'sh:maxCount 2' in handle.read()
    # The component's own constraints of that shape are still overridden.
    replaced = _as_override(load(plant), SHACL + 'FilterShape',
                            ['iffBaseEntities:hasStrength', 'ngsild:hasValue'],
                            'sh:maxInclusive', '150', False)
    assert replaced and 'override' in replaced['message']


def test_the_views_say_what_comes_from_a_component(plant):
    """Every row a component wrote carries its origin; a shape the package
    added to is composed."""
    from semforge.cooked.knowledge import build_knowledge
    from semforge.cooked.shapes import build_shapes
    from semforge.cooked.sparqlbench import add_constraint as add_sparql
    from semforge.editor.composed import mark
    from semforge.editor.views import _serialise_knowledge

    add_sparql(load(plant), SHACL + 'CutterShape', 'A rule of the plant')
    package = load(plant)
    rows = mark({'roots': build_shapes(package)}, package)['roots']
    by_iri = {row['iri']: row for row in rows}
    assert by_iri[SHACL + 'FilterShape']['origin'] == 'example'
    assert by_iri[SHACL + 'CutterShape'].get('extended') == 'example'
    assert 'origin' not in by_iri[SHACL + 'CutterShape']
    assert not by_iri['https://example.org/plant/shacl/FilterStrengthFloor'].get('origin')
    knowledge = mark({'roots': [_serialise_knowledge(n) for n in build_knowledge(package)]},
                     package)

    def walk(node):
        yield node
        for child in node.get('children', []):
            yield from walk(child)
    origins = {n.get('origin') for root in knowledge['roots'] for n in walk(root)}
    assert 'example' in origins


def test_the_tree_shows_a_component_entity_read_only(plant):
    from semforge.cooked.examples import build_suite

    def rows(node):
        yield node
        for child in node.children:
            yield from rows(child)

    roots = build_suite(load(plant))
    component = next(r for root in roots for r in rows(root) if r.label == 'example 1.0.0')
    entities = [c for c in component.children if c.kind == 'entity']
    assert entities and all(e.component == 'example' for e in entities)
    assert not any(r.editable for e in entities for r in rows(e))


def test_the_package_view_lists_components_and_overrides(plant):
    from semforge.cooked.project import build_project

    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    groups = {node.label: node for node in build_project(load(plant))}
    assert [c.label for c in groups['Components'].children] == ['example']
    assert 'replaces 100.0' in groups['Overrides'].children[0].detail


def test_the_editor_scenario(tmp_path):
    from semforge.cooked.sparqlbench import add_constraint, holders, save_query
    from semforge.editor.edits import add_component_feature, assemble_feature
    from semforge.package.archive import verify
    from semforge.package.scaffold import create_package

    generated = _copy_example(str(tmp_path / 'generated'))        # what the tools write
    plant = str(tmp_path / 'plant')
    os.makedirs(plant)
    create_package(plant, name='plant', namespace='https://example.org/plant/')

    added = add_component_feature(None, {'uri': plant, 'source': generated})
    assert added['ok'], added
    assert added['name'] == 'example' and added['made'] == []    # New project… made them
    assert os.listdir(os.path.join(plant, 'components')) == ['example-1.0.0.kms.zip']

    package = load(plant)
    theirs = len(list(package.shapes.objects(URIRef(SHACL + 'FilterShape'), SH.sparql)))
    made = add_constraint(package, SHACL + 'FilterShape', 'Filter stronger than 50')
    # Said about the component's shape IRI itself, in the package's own file.
    own = SHACL + 'FilterShape'
    assert made['file'] == os.path.join(plant, 'shacl.ttl')
    with open(made['file'], encoding='utf-8') as handle:
        text = handle.read()
    assert f'<{own}> a sh:NodeShape' in text and 'sh:SPARQLConstraint' in text
    package = load(plant)
    body = holders(package, own)[made['index']]['query']
    save_query(package, own, made['index'], RULE, body)
    # A second rule about the same component shape lands in the same statement.
    again = add_constraint(load(plant), own, 'Another rule')
    assert again['file'] == made['file'] and again['index'] == made['index'] + 1
    with open(os.path.join(plant, '.semforge', 'components', os.listdir(
            os.path.join(plant, '.semforge', 'components'))[0], 'shacl.ttl'),
            encoding='utf-8') as handle:
        assert 'Filter stronger than 50' not in handle.read()   # the component untouched

    done = assemble_feature(None, {'uri': plant, 'parent': str(tmp_path / 'out')})
    assert done['ok'], done
    assert done['components'] == ['example 1.0.0']
    verified = verify(done['archive'])
    assert verified.ok and verified.name == 'plant', verified.problems
    flat = load(done['folder'])
    assert not flat.components
    rules = list(flat.shapes.objects(URIRef(own), SH.sparql))
    assert len(rules) == theirs + 2
    # Every entity names the package's context, which says what the component's does.
    with open(os.path.join(done['folder'], 'context.jsonld'), encoding='utf-8') as handle:
        context = json.load(handle)['@context']
    assert isinstance(context, list) and 'iffBaseEntities' in json.dumps(context)
    assert len(flat.model) > 0


def test_an_entity_the_package_extends_is_composed_not_the_components(plant):
    """Hide components keeps an extended entity, with what the package adds:
    the entity row is composed, the component's attribute rows are its."""
    from semforge.cooked.examples import add_attribute
    from semforge.editor.composed import mark

    package, model = _component_model(plant)
    own = os.path.join(plant, 'model-instance.jsonld')

    def rows():
        # As the model tree writes it: `origin` empty, decided by the marking.
        children = [{'kind': 'attribute', 'label': 'hasState', 'file': model},
                    {'kind': 'attribute', 'label': 'hasStrength', 'file': own}]
        return [{'kind': 'entity', 'entity': 'urn:cutter:1', 'file': model, 'origin': '',
                 'children': children},
                {'kind': 'entity', 'entity': 'urn:filter:1', 'file': model}]
    before, _ = mark(rows(), package)
    assert before.get('origin') and 'extended' not in before
    # The same loaded package, as the server keeps it across an edit.
    add_attribute(package, 'urn:cutter:1', 'iffBaseEntities:hasStrength', value=7, file=model)
    entity, other = mark(rows(), package)
    assert entity.get('extended') and not entity.get('origin')
    assert entity['children'][0].get('origin') and not entity['children'][1].get('origin')
    assert other.get('origin') and 'extended' not in other


def test_the_package_wide_views_run_off_the_request_thread():
    """A page is answered while the package-wide views are computed: those run
    in the server's thread pool; pages and edits stay on the request thread."""
    from pygls.constants import ATTR_EXECUTE_IN_THREAD

    import semforge.editor.edits  # noqa: F401 -- registers its requests
    import semforge.editor.views  # noqa: F401 -- registers its requests
    from semforge.editor import protocol

    features = protocol.server.protocol.fm.features
    assert {'semforge/knowledge', 'semforge/shapes', 'semforge/health'} == set(protocol.THREADED)
    for name in protocol.THREADED:
        assert getattr(features[name], ATTR_EXECUTE_IN_THREAD, False), name
    for name in ('semforge/addAttribute', 'semforge/addComponent', 'semforge/model',
                 'semforge/modelPage', 'semforge/tree'):
        assert not getattr(features[name], ATTR_EXECUTE_IN_THREAD, False), name
    # One worker: views side by side would take the interpreter from the pages.
    assert protocol.server._max_workers == 1


def test_a_new_entity_descends_from_the_packages_or_a_components_root(plant):
    from semforge.cooked.choices import entity_roots

    with open(os.path.join(plant, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('entityRoot: https://example.org/plant/Entity\n')
    roots = entity_roots(load(plant))
    assert roots[0] == URIRef('https://example.org/plant/Entity')
    assert URIRef(ENTITIES + 'Entity') in roots


def test_a_subclass_of_a_components_class_is_the_packages(plant):
    from rdflib import RDFS

    from semforge.cooked.knowledge import add_entity_type

    with open(os.path.join(plant, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('namespaces:\n  plantEntities: https://example.org/plant/entities/\n')
    done = add_entity_type(load(plant), 'SpecialFilter', 'iffBaseEntities:Filter')
    assert done['file'] == os.path.join(plant, 'knowledge.ttl')
    package = load(plant)
    assert (URIRef(done['iri']), RDFS.subClassOf, URIRef(ENTITIES + 'Filter')) in package.knowledge
    assert package.component_of(package.index('knowledge').file_for(URIRef(done['iri']))) is None


def test_update_component_refuses_asks_and_reports(plant, versions):
    """Update component…: another major and an older version are offered, not
    taken; what breaks the package's own layer is refused with the report and
    taken only when forced."""
    from semforge.editor.edits import update_component_feature

    def update(version, **asked):
        return update_component_feature(None, dict({'uri': plant, 'name': 'example',
                                                    'source': versions[version].path}, **asked))

    major = update('2.0.0')
    assert major['ok'] and not major['applied'] and major['offer'] == 'switch'
    assert comp.declared(plant)[0][0].version == '1.0.0'
    assert update('1.0.1')['applied']
    older = update('1.0.0')
    assert not older['applied'] and older['offer'] == 'downgrade'
    assert update('1.0.0', downgrade=True)['applied']

    # The package extends urn:cutter:1, which 1.2.0 no longer has.
    with open(os.path.join(plant, 'model-instance.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'id': 'urn:cutter:1', 'type': 'iffBaseEntities:Machine'}], handle)
    broken = update('1.2.0')
    assert broken['ok'] and not broken['applied'] and broken['brokenEntities']
    assert comp.declared(plant)[0][0].version == '1.0.0'
    assert update('1.2.0', force=True)['applied']
    assert comp.declared(plant)[0][0].version == '1.2.0'


def test_an_override_removed_gives_the_component_its_value_back(plant):
    from semforge.editor.edits import remove_override_feature

    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasStrength',
                     'sh:maxInclusive', 120)
    assert load(plant).overrides
    done = remove_override_feature(None, {'uri': plant, 'index': 0})
    assert done['ok'] and 'maxInclusive' in done['override']
    package = load(plant)
    assert not package.overrides
    values = {str(v) for v in package.shapes.objects(None, SH.maxInclusive)}
    assert '100.0' in values and '120' not in values
    assert not remove_override_feature(None, {'uri': plant, 'index': 0})['ok']


def test_a_component_removed_with_its_archive(plant):
    from semforge.editor.edits import remove_component_feature

    archive = os.path.join(plant, load(plant).components[0].source)
    assert os.path.isfile(archive)
    done = remove_component_feature(None, {'uri': plant, 'name': 'example'})
    assert done['ok'] and done['name'] == 'example'
    assert not os.path.exists(archive)
    assert not comp.declared(plant)[0]


def test_a_components_rules_stay_once_the_package_adds_to_its_shape(plant):
    """The shape page, bench and severity list a component's SPARQL rules
    and the package's own on its shape: the component's first, read-only."""
    from semforge.cooked.sparqlbench import add_constraint, holders, save_query

    shape = SHACL + 'StateOnFilterShape'
    theirs = holders(load(plant), shape)
    assert len(theirs) == 1 and load(plant).component_of(theirs[0]['file'])
    add_constraint(load(plant), shape, 'too strong')
    both = holders(load(plant), shape)
    own = os.path.join(plant, 'shacl.ttl')
    assert [h['file'] for h in both] == [theirs[0]['file'], own]
    assert both[0]['query'] == theirs[0]['query']
    with pytest.raises(Exception):                             # read-only
        save_query(load(plant), shape, 0, RULE, theirs[0]['query'])
    assert save_query(load(plant), shape, 1, RULE, both[1]['query'])['file'] == own


def test_another_value_for_a_components_constraint_is_an_override(plant, monkeypatch):
    """Add constraint… with a parameter the component's attribute already
    carries declares an override: a second property shape would only be
    conjoined with the component's stricter one."""
    from semforge.cooked.tree import component_carries
    from semforge.editor import edits

    monkeypatch.setattr(edits.validation, 'publish', lambda *args: None)
    package = load(plant)
    shape = SHACL + 'FilterShape'
    assert component_carries(package, shape, ['iffBaseEntities:hasStrength'], 'sh:maxInclusive')
    assert not component_carries(package, shape, ['iffBaseEntities:hasStrength'], 'sh:minLength')
    assert not component_carries(package, shape, ['iffBaseEntities:hasStrength'],
                                 'sh:maxInclusive', 'attribute')
    own = os.path.join(plant, 'shacl.ttl')
    with open(own, encoding='utf-8') as handle:
        before = handle.read()
    done = edits.set_constraint(None, {'uri': plant, 'shape': shape, 'add': True,
                                       'path': ['iffBaseEntities:hasStrength'],
                                       'parameter': 'sh:maxInclusive', 'value': '150'})
    assert done['ok'] and 'override' in done['message'], done
    with open(own, encoding='utf-8') as handle:
        assert handle.read() == before
    assert [o.value for o in comp.declared(plant)[1]] == [150]


def test_an_override_keeps_the_text_typed():
    from semforge.editor.edits import _scalar

    assert _scalar('150', 'sh:maxInclusive') == 150
    assert _scalar('1.5', 'maxExclusive') == 1.5
    assert _scalar('123', 'sh:pattern') == '123'
    assert _scalar('007', 'sh:hasValue') == '007'
    assert _scalar(True, 'sh:closed') is True


def test_each_component_brings_its_own_root(plant):
    """With no root declared, the package's own root and the component's come
    from their own shapes: hierarchies with no common ancestor give both."""
    from semforge.cooked.choices import entity_roots

    with open(os.path.join(plant, 'knowledge.ttl'), 'w', encoding='utf-8') as handle:
        handle.write('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
                     '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
                     '<https://example.org/plant/Line> a owl:Class .\n'
                     '<https://example.org/plant/Cell> a owl:Class ; '
                     'rdfs:subClassOf <https://example.org/plant/Line> .\n'
                     '<https://example.org/plant/Robot> a owl:Class ; '
                     'rdfs:subClassOf <https://example.org/plant/Line> .\n')
    with open(os.path.join(plant, 'shacl.ttl'), 'w', encoding='utf-8') as handle:
        handle.write('@prefix sh: <http://www.w3.org/ns/shacl#> .\n'
                     '<https://example.org/plant/shacl/CellShape> a sh:NodeShape ; '
                     'sh:targetClass <https://example.org/plant/Cell> .\n'
                     '<https://example.org/plant/shacl/RobotShape> a sh:NodeShape ; '
                     'sh:targetClass <https://example.org/plant/Robot> .\n')
    roots = entity_roots(load(plant))
    assert roots[0] == URIRef('https://example.org/plant/Line')
    assert URIRef(ENTITIES + 'Entity') in roots and len(roots) == 2


def test_a_type_beneath_a_components_class_is_named_in_the_packages_namespace(plant):
    from semforge.cooked.knowledge import add_entity_type

    with pytest.raises(PackageError, match='namespaces'):
        add_entity_type(load(plant), 'SpecialFilter', 'iffBaseEntities:Filter')
    with open(os.path.join(plant, 'kms.yaml'), 'a', encoding='utf-8') as handle:
        handle.write('namespaces:\n  plantEntities: https://example.org/plant/entities/\n')
    done = add_entity_type(load(plant), 'SpecialFilter', 'iffBaseEntities:Filter')
    assert done['iri'] == 'https://example.org/plant/entities/SpecialFilter'


def test_an_extended_card_is_composed_on_the_way_out(plant):
    """The Main page's card of a component's entity the package extends stays
    composed through the marking: not dimmed, not hidden."""
    from semforge.cooked.casepage import build_model_page
    from semforge.cooked.examples import add_attribute
    from semforge.cooked.typepage import PENDING
    from semforge.editor.composed import mark

    package, model = _component_model(plant)
    add_attribute(package, 'urn:cutter:1', 'iffBaseEntities:hasStrength', value=7, file=model)
    package = load(plant)
    page = mark(build_model_page(package, PENDING), package)
    cards = [c for f in page['files'] for c in f['cards'] if c['id'] == 'urn:cutter:1']
    theirs = next(c for c in cards if c['file'] == model)
    assert not theirs.get('origin') and theirs['extended'] == 'example'
    added = [r for r in theirs['attributes'] if r['term'] == 'iffBaseEntities:hasStrength']
    assert added and not added[0].get('origin')


def test_an_edits_answer_is_not_marked(plant, monkeypatch):
    """An edit's answer is sent without loading the package it just wrote."""
    from semforge.editor import protocol, session

    loads = []
    monkeypatch.setattr(session, 'package_for', lambda root: loads.append(root))
    session.before_request({'uri': plant})
    session.forget(plant)
    assert session.wrote()
    assert protocol._composed({'ok': True, 'file': plant}, {'uri': plant}) == \
        {'ok': True, 'file': plant}
    assert not loads
    session.before_request({'uri': plant})
    assert not session.wrote()
