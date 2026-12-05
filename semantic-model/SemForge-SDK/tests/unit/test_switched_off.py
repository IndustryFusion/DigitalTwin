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

"""Switched-off shapes in the editor (semforge-sdk/switched-off-shapes)."""

import os
import re
from unittest import mock

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import SH

from semforge.cooked import switchedoff as so
from semforge.errors import PackageError
from semforge.package import components as comp
from semforge.package import component_ops as ops
from semforge.package import load
from semforge.package.archive import pack

import test_components as base

SHACL, ENTITIES = base.SHACL, base.ENTITIES
archives, plant = base.archives, base.plant
CUTTER, FILTER = SHACL + 'CutterShape', SHACL + 'FilterShape'
STATE_ON_CUTTER = SHACL + 'StateOnCutterShape'
CARTRIDGE = ENTITIES + 'hasCartridge'
TWO = 'https://example.org/own/TwoChecksShape'

TWO_CHECKS = """
@prefix own: <https://example.org/own/> .

own:TwoChecksShape a sh:NodeShape ;
    sh:targetClass iffBaseEntities:Filter ;
    sh:sparql [ a sh:SPARQLConstraint ;
            sh:message "first" ;
            sh:select "SELECT $this WHERE { $this a ?type . FILTER(false) }" ] ;
    sh:sparql [ a sh:SPARQLConstraint ;
            sh:deactivated true ;
            sh:message "second" ;
            sh:select "SELECT $this WHERE { $this a ?other . FILTER(false) }" ] .
"""


def _switch_off_in_text(text):
    """CutterShape and FilterShape's hasCartridge switched off where written,
    and a shape with two SPARQL constraints, one of them switched off."""
    text = text.replace('sh:targetClass iffBaseEntities:Cutter .',
                        'sh:targetClass iffBaseEntities:Cutter ;\n    sh:deactivated true .', 1)
    text = text.replace('sh:path iffBaseEntities:hasCartridge ;',
                        'sh:path iffBaseEntities:hasCartridge ;\n            '
                        'sh:deactivated true ;', 1)
    return text + TWO_CHECKS


@pytest.fixture
def own(tmp_path):
    """A package without components that switches off in its own shapes."""
    return base._copy_example(str(tmp_path / 'own'), edit=_switch_off_in_text)


@pytest.fixture
def shipped(tmp_path):
    """A package built on a component whose own file switches CutterShape off."""
    def cutter_off(text):
        return text.replace('sh:targetClass iffBaseEntities:Cutter .',
                            'sh:targetClass iffBaseEntities:Cutter ;\n    sh:deactivated true .', 1)
    archive = pack(base._copy_example(str(tmp_path / 'v1'), edit=cutter_off),
                   output=str(tmp_path / 'example-1.0.0.kms.zip'))
    root = str(tmp_path / 'plant')
    ops.add(root, archive.path)
    return root


def _overridden(plant):
    ops.add_override(plant, 'iffBaseShacl:CutterShape', deactivate=True,
                     reason='not used here')
    ops.add_override(plant, 'iffBaseShacl:FilterShape', 'iffBaseEntities:hasCartridge',
                     deactivate=True)
    return load(plant)


def _rows(node):
    if isinstance(node, list):
        for item in node:
            yield from _rows(item)
    elif isinstance(node, dict):
        yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _rows(value)


def _marked(payload):
    return [row for row in _rows(payload) if 'switchedOff' in row]


# -- what is switched off, and by what ------------------------------------------

def test_an_override_switches_off_a_shape_and_a_property(plant):
    found = so.read(_overridden(plant))
    shape = found.shapes[CUTTER]
    assert shape['by'] == 'override' and shape['override'] == 0
    assert shape['text'] == 'iffBaseShacl:CutterShape: deactivated'
    assert shape['reason'] == 'not used here' and shape['canSwitchOn']
    manifest, line = shape['definedAt'].rsplit(':', 1)
    assert manifest == os.path.join(plant, 'kms.yaml')
    with open(manifest, encoding='utf-8') as handle:
        assert handle.read().splitlines()[int(line) - 1].startswith('overrides:')
    prop = found.properties[(FILTER, (CARTRIDGE,))]
    assert prop['by'] == 'override' and prop['override'] == 1 and prop['kind'] == 'property'
    assert not found.checks


def test_the_own_statements_are_found_where_they_are_written(own):
    found = so.read(load(own))
    shapes = os.path.join(own, 'shacl.ttl')
    with open(shapes, encoding='utf-8') as handle:
        lines = handle.read().splitlines()
    for mark in (found.shapes[CUTTER], found.properties[(FILTER, (CARTRIDGE,))]):
        assert mark['by'] == 'statement' and mark['component'] == '' and mark['canSwitchOn']
        path, line = mark['definedAt'].rsplit(':', 1)
        assert path == shapes and 'sh:deactivated true' in lines[int(line) - 1]
    [(key, check)] = found.checks.items()
    assert key[0] == TWO and '?other' in key[1] and check['kind'] == 'constraint'


def test_a_component_that_switches_off_itself(shipped):
    mark = so.read(load(shipped)).shapes[CUTTER]
    assert mark['by'] == 'statement' and mark['component'] == 'example'
    assert not mark['canSwitchOn']


def test_nothing_switched_off(plant):
    package = load(plant)
    assert not so.read(package)
    payload = {'roots': [{'kind': 'shape', 'shape': CUTTER, 'iri': CUTTER}]}
    assert so.mark(payload, package) == {'roots': [{'kind': 'shape', 'shape': CUTTER,
                                                    'iri': CUTTER}]}
    assert not so.maybe(plant)


# -- the mark on the views --------------------------------------------------------

def test_the_shapes_view_marks_the_switched_off_shape(plant):
    from semforge.cooked.shapes import build_shapes

    package = _overridden(plant)
    rows = so.mark({'roots': build_shapes(package)}, package, 'semforge/shapes')['roots']
    marked = [row for row in rows if row.get('switchedOff')]
    assert [row['iri'] for row in marked] == [CUTTER]
    assert marked[0]['switchedOff']['here'] and marked[0]['switchedOff']['override'] == 0


def test_the_shape_page_marks_a_switched_off_property(plant):
    from semforge.cooked.shapepage import build_shape_page

    package = _overridden(plant)
    page = so.mark(build_shape_page(package, FILTER), package, 'semforge/shapePage')
    assert 'switchedOff' not in page
    by_term = {row['attribute']: row for row in page['attributes']}
    cartridge = by_term[CARTRIDGE]
    assert cartridge['switchedOff']['here'] and cartridge['switchedOff']['override'] == 1
    within = [p for p in cartridge['parameters'] if p.get('switchedOff')]
    assert within and not any(p['switchedOff']['here'] for p in within)
    assert all('switchedOff' not in row for term, row in by_term.items() if term != CARTRIDGE)


def test_the_constraints_tree_marks_an_own_shape_full_and_summary(own):
    from semforge.cooked import build_tree
    from semforge.editor.protocol import serialise
    from semforge.editor.slim import slim_constraints
    from semforge.editor.views import _type_hierarchy

    package = load(own)
    full = {'roots': [serialise(n) for n in build_tree(package)],
            'types': _type_hierarchy(package)}
    marked = so.mark(dict(full), package, 'semforge/tree')
    cutter = [row for row in _marked(marked) if row['shape'] == CUTTER]
    assert any(row['kind'] == 'shape' and row['switchedOff']['here'] for row in cutter)
    assert any(row['kind'] == 'attribute' and not row['switchedOff']['here'] for row in cutter)
    assert all(row['switchedOff']['by'] == 'statement' for row in cutter)
    summary = so.mark({'roots': slim_constraints(full['roots'], full)}, package,
                      'semforge/tree')
    cartridge = [row for row in _marked(summary)
                 if row['shape'] == FILTER and row.get('kind') == 'attribute']
    assert cartridge and all(row['switchedOff']['here'] for row in cartridge)


def test_a_rule_switched_off_marks_the_page_and_its_checks(plant):
    from semforge.cooked.shapepage import build_shape_page

    ops.add_override(plant, 'iffBaseShacl:StateOnCutterShape', deactivate=True)
    package = load(plant)
    page = so.mark(build_shape_page(package, STATE_ON_CUTTER), package, 'semforge/shapePage')
    assert page['switchedOff']['here'] and page['switchedOff']['by'] == 'override'
    assert page['checks'] and all(c['switchedOff'] and not c['switchedOff']['here']
                                  for c in page['checks'])


def test_only_the_switched_off_sparql_constraint_is_marked(own):
    from semforge.cooked.shapepage import build_shape_page
    from semforge.cooked.sparqlbench import bench_page

    package = load(own)
    page = so.mark(build_shape_page(package, TWO), package, 'semforge/shapePage')
    assert 'switchedOff' not in page
    marked = [c for c in page['checks'] if c.get('switchedOff')]
    assert len(page['checks']) == 2 and len(marked) == 1
    assert marked[0]['switchedOff']['here'] and marked[0]['message'] == 'second'
    bench = so.mark(bench_page(package, TWO, 0), package, 'semforge/sparqlBench')
    holders = [h for h in bench['holders'] if h.get('switchedOff')]
    assert len(bench['holders']) == 2 and len(holders) == 1 and holders[0]['index'] == 1


def test_the_type_page_marks_and_leaves_out_a_switched_off_minimum(own):
    from semforge.cooked.typepage import build_type_page

    package = load(own)
    page = so.mark(build_type_page(package, ENTITIES + 'Filter'), package,
                   'semforge/typePage')
    cartridge = next(row for row in page['attributes'] if row['attribute'] == CARTRIDGE)
    assert cartridge['switchedOff']['here']
    assert not cartridge['presence'].startswith('required')
    assert [c for c in cartridge['contributions'] if c.get('switchedOff')]


def test_the_type_page_counts_a_property_that_is_on():
    from semforge.cooked.accumulate import accumulate

    row = {'label': 'hasFilter', 'path': ['ex:hasFilter'], 'shape': 'urn:s',
           'shapeName': 's', 'parameters': [{'parameter': 'sh:minCount', 'value': '1',
                                             'layer': 'attribute'}],
           'violations': [], 'value': 'any', 'kind': 'Property'}
    assert accumulate([row]) == [row]


# -- the request hook -------------------------------------------------------------

def test_every_response_is_marked_on_its_way_out(own):
    from semforge.editor import protocol, session

    session._this_request.wrote = False         # as a request that only reads
    rows = {'roots': [{'kind': 'shape', 'shape': CUTTER, 'iri': CUTTER},
                      {'kind': 'shape', 'shape': FILTER, 'iri': FILTER}]}
    done = protocol._switched_off(rows, {'uri': own}, 'semforge/shapes')
    assert [r['shape'] for r in _marked(done)] == [CUTTER]
    assert protocol._switched_off('text', {'uri': own}) == 'text'
    assert protocol._switched_off({'a': 1}, {'uri': '/nowhere/at/all'}) == {'a': 1}


def test_a_package_without_any_is_not_loaded_for_the_mark(plant):
    from semforge.editor import protocol, session

    session._this_request.wrote = False
    with mock.patch.object(session, 'package_for') as loading:
        rows = {'roots': [{'kind': 'shape', 'shape': CUTTER}]}
        assert protocol._switched_off(rows, {'uri': plant}) == rows
        loading.assert_not_called()


# -- switching on ----------------------------------------------------------------

def test_switching_on_removes_the_override(plant):
    from semforge.cooked.shapes import build_shapes

    package = _overridden(plant)
    done = so.switch_on(package, CUTTER, override=0)
    assert 'CutterShape' in done['override']
    left = comp.declared(plant)[1]
    assert [o.describe() for o in left] == \
        ['iffBaseShacl:FilterShape / iffBaseEntities:hasCartridge: deactivated']
    package = load(plant)
    rows = so.mark({'roots': build_shapes(package)}, package)['roots']
    assert not any(row.get('switchedOff') for row in rows if row['iri'] == CUTTER)


def test_switching_on_a_property_by_its_path_as_written(plant):
    package = _overridden(plant)
    so.switch_on(package, FILTER, ['iffBaseEntities:hasCartridge'], override=1)
    assert [o.shape for o in comp.declared(plant)[1]] == ['iffBaseShacl:CutterShape']


def test_a_changed_kms_yaml_is_refused(plant):
    package = _overridden(plant)
    with open(os.path.join(plant, 'kms.yaml'), encoding='utf-8') as handle:
        before = handle.read()
    for number, shape in ((1, CUTTER), (5, CUTTER), (0, FILTER)):
        with pytest.raises(PackageError, match='overrides in kms.yaml changed'):
            so.switch_on(package, shape, override=number)
    with open(os.path.join(plant, 'kms.yaml'), encoding='utf-8') as handle:
        assert handle.read() == before


def _graph(path):
    return Graph().parse(path, format='turtle')


def _only_this_went(before, after, subject_of):
    """`after` is `before` without the one `sh:deactivated true` of the node
    `subject_of(before)` picks -- compared as graphs, blank nodes and all."""
    from rdflib.compare import isomorphic

    subject = subject_of(before)
    assert (subject, SH.deactivated, Literal(True)) in before
    before.remove((subject, SH.deactivated, Literal(True)))
    assert isomorphic(before, after)


def _cartridge_of_filter(graph):
    return next(p for p in graph.objects(URIRef(FILTER), SH.property)
                if (p, SH.path, URIRef(CARTRIDGE)) in graph)


def test_switching_on_the_own_property_changes_nothing_else(own):
    shapes = os.path.join(own, 'shacl.ttl')
    before = _graph(shapes)
    so.switch_on(load(own), FILTER, ['iffBaseEntities:hasCartridge'])
    _only_this_went(before, _graph(shapes), _cartridge_of_filter)
    assert (FILTER, (CARTRIDGE,)) not in so.read(load(own)).properties


def test_switching_on_the_own_shape_at_the_end_of_its_statement(own):
    shapes = os.path.join(own, 'shacl.ttl')
    before = _graph(shapes)
    so.switch_on(load(own), CUTTER)
    _only_this_went(before, _graph(shapes), lambda graph: URIRef(CUTTER))
    with open(shapes, encoding='utf-8') as handle:
        assert 'sh:targetClass iffBaseEntities:Cutter .' in handle.read()


def test_switching_on_one_own_sparql_constraint(own):
    shapes = os.path.join(own, 'shacl.ttl')
    before = _graph(shapes)
    query = next(iter(so.read(load(own)).checks))[1]
    so.switch_on(load(own), TWO, query=query)
    _only_this_went(before, _graph(shapes), lambda graph: next(
        h for h in graph.objects(URIRef(TWO), SH.sparql)
        if (h, SH.deactivated, Literal(True)) in graph))
    assert not so.read(load(own)).checks


def test_a_components_own_statement_cannot_be_switched_on(shipped):
    with pytest.raises(PackageError, match='component example switches it off itself'):
        so.switch_on(load(shipped), CUTTER)


def test_nothing_to_switch_on(own):
    with pytest.raises(PackageError, match='nothing here says sh:deactivated'):
        so.switch_on(load(own), SHACL + 'MachineShape')


@pytest.mark.parametrize('text, written', [
    ('[ sh:a 1 ;\n  sh:deactivated true ;\n  sh:b 2 ]', '[ sh:a 1 ;\n  sh:b 2 ]'),
    ('[ sh:a 1 ;\n  sh:deactivated true ]', '[ sh:a 1 ]'),
    ('[ sh:a 1 ; sh:deactivated true ; ]', '[ sh:a 1 ]'),
    ('<s> sh:a 1 ;\n    sh:deactivated true .', '<s> sh:a 1 .'),
    ('[ sh:deactivated true ]', '[ ]'),
])
def test_the_statement_is_taken_out_with_its_separator(text, written):
    start = text.index('sh:deactivated')
    assert so._without(text, start, start + len('sh:deactivated true')) == written


# -- the request -----------------------------------------------------------------

def test_the_switch_on_request(own):
    from semforge.editor import switching, validation

    uri = f'file://{own}/shacl.ttl'
    with mock.patch.object(validation, 'publish') as published:
        done = switching.switch_on_feature(mock.MagicMock(), {'uri': uri, 'shape': CUTTER})
        assert done['ok'] and done['file'].endswith('shacl.ttl')
        published.assert_called_once()
        again = switching.switch_on_feature(mock.MagicMock(), {'uri': uri, 'shape': CUTTER})
        assert not again['ok'] and 'nothing here' in again['error']
    assert not switching.switch_on_feature(None, {'uri': 'file:///nowhere'})['ok']


def test_the_switch_on_request_for_an_override(plant):
    from semforge.editor import switching

    _overridden(plant)
    done = switching.switch_on_feature(None, {'uri': plant, 'shape': CUTTER, 'override': 0})
    assert done['ok'] and 'CutterShape' in done['override']


# -- the pages and the trees, from real payloads ------------------------------------

def _drive(tmp_path, scenario, target='extension.js'):
    import json
    import shutil
    import subprocess

    node = shutil.which('node')
    if node is None:
        pytest.skip('node is not installed')
    sdk = os.path.join(os.path.dirname(__file__), '..', '..')
    for name in ('shacl.ttl', 'knowledge.ttl', 'model-instance.jsonld'):
        (tmp_path / name).write_text('')
    path = tmp_path / 'scenario.json'
    path.write_text(json.dumps(scenario))
    out = subprocess.run([node, os.path.join(sdk, 'tests', 'harness', 'drive.js'), str(tmp_path),
                          os.path.join(sdk, 'vscode', 'src', target), str(path)],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def _asked(seen, method):
    return [r['params'] for r in seen['requests'] if r['method'] == method]


def _executed(seen, command):
    return [e['args'][0] for e in seen['executed'] if e['command'] == command]


def _scripts_parse(tmp_path, html):
    from test_page_scripts import _scripts_parse as parse
    parse(tmp_path, html)


SWITCHED_ON = {'ok': True, 'switchedOn': 'override removed'}


def test_the_shape_page_shows_the_badge_and_switches_on(tmp_path, plant):
    from semforge.cooked.shapepage import build_shape_page

    ops.add_override(plant, 'iffBaseShacl:StateOnCutterShape', deactivate=True)
    package = load(plant)
    page = so.mark(build_shape_page(package, STATE_ON_CUTTER), package, 'semforge/shapePage')
    seen = _drive(tmp_path, {
        'command': 'semforge.openShapePage',
        'node': {'raw': {'kind': 'shape', 'shape': STATE_ON_CUTTER, 'children': []},
                 'packageUri': 'file:///pkg/shacl.ttl'},
        'webviewMessages': [{'command': 'pageSwitchOn'}],
        'replies': {'semforge/shapePage': dict(page, ok=True)}})
    html = seen['webviews'][0]['html'][-1]
    assert 'SHACL shape:' in html and '⊘ switched off' in html
    assert 'data-action="pageSwitchOn"' in html and 'data-action="pageShowSwitchedOff"' in html
    assert html.count('class="check off"') == len(page['checks'])
    _scripts_parse(tmp_path, html)
    [given] = _executed(seen, 'semforge.switchOn')
    assert given['mark'] == page['switchedOff'] and given['packageUri']

    # The command it ran: asks, then sends what switched it off.
    seen = _drive(tmp_path, {
        'command': 'semforge.switchOn', 'node': given, 'answer': 'Switch on',
        'replies': {'semforge/switchOn': SWITCHED_ON}})
    assert _asked(seen, 'semforge/switchOn') == [
        {'uri': given['packageUri'], 'shape': STATE_ON_CUTTER, 'path': [], 'override': 0}]
    assert any('removed from kms.yaml' in w for w in seen['warnings'])


def test_the_shape_page_switches_on_one_attribute(tmp_path, plant):
    from semforge.cooked.shapepage import build_shape_page

    package = _overridden(plant)
    page = so.mark(build_shape_page(package, FILTER), package, 'semforge/shapePage')
    row = next(i for i, r in enumerate(page['attributes']) if r['attribute'] == CARTRIDGE)
    seen = _drive(tmp_path, {
        'command': 'semforge.openShapePage',
        'node': {'raw': {'kind': 'shape', 'shape': FILTER, 'children': []},
                 'packageUri': 'file:///pkg/shacl.ttl'},
        'webviewMessages': [{'command': 'switchOn', 'row': row}],
        'replies': {'semforge/shapePage': dict(page, ok=True)}})
    html = seen['webviews'][0]['html'][-1]
    assert f'data-action="switchOn" data-row="{row}"' in html
    [given] = _executed(seen, 'semforge.switchOn')
    assert given['mark'] == page['attributes'][row]['switchedOff'] and given['mark']['override'] == 1


def test_the_type_page_marks_the_attribute(tmp_path, own):
    from semforge.cooked.typepage import build_type_page

    package = load(own)
    page = so.mark(build_type_page(package, ENTITIES + 'Filter'), package, 'semforge/typePage')
    row = next(i for i, r in enumerate(page['attributes']) if r['attribute'] == CARTRIDGE)
    seen = _drive(tmp_path, {
        'command': 'semforge.openTypePage',
        'node': {'raw': {'kind': 'type', 'targetClass': ENTITIES + 'Filter', 'children': []},
                 'packageUri': 'file:///pkg/shacl.ttl'},
        'webviewMessages': [{'command': 'showSwitchedOff', 'row': row},
                            {'command': 'switchOn', 'row': row}],
        'replies': {'semforge/typePage': dict(page, ok=True)}})
    html = seen['webviews'][0]['html'][-1]
    assert '⊘ switched off' in html and 'off-here' in html
    _scripts_parse(tmp_path, html)
    [shown] = _executed(seen, 'semforge.showSwitchedOff')
    [given] = _executed(seen, 'semforge.switchOn')
    assert shown['mark'] == given['mark'] == page['attributes'][row]['switchedOff']
    assert given['mark']['by'] == 'statement' and 'shacl.ttl:' in given['mark']['definedAt']


def test_the_sparql_workbench_marks_the_switched_off_query(tmp_path, own):
    from semforge.cooked.sparqlbench import bench_page

    package = load(own)
    page = so.mark(bench_page(package, TWO, 1), package, 'semforge/sparqlBench')
    seen = _drive(tmp_path, {'mode': 'render', 'function': 'renderSparqlBench', 'payload': page,
                             'options': {'nonce': 'n1'}}, 'sparqlpage.js')
    assert '⊘ switched off' in seen['html'] and 'data-action="checkSwitchOn" >' in seen['html']
    assert len(re.findall(r'class="tab[^"]* off"', seen['html'])) == 1
    first = so.mark(bench_page(package, TWO, 0), package, 'semforge/sparqlBench')
    html = _drive(tmp_path, {'mode': 'render', 'function': 'renderSparqlBench', 'payload': first,
                             'options': {'nonce': 'n1'}}, 'sparqlpage.js')['html']
    assert '⊘ switched off' not in html and 'data-action="checkSwitchOn" >' not in html
    assert len(re.findall(r'class="tab[^"]* off"', html)) == 1


def test_the_shapes_view_folds_the_marker_beneath(tmp_path, plant):
    from semforge.cooked.shapes import build_shapes

    package = _overridden(plant)
    rows = so.mark({'roots': build_shapes(package)}, package, 'semforge/shapes')['roots']
    seen = _drive(tmp_path, {'mode': 'tree', 'provider': 'ShapesTreeProvider',
                             'uri': 'file:///pkg/shacl.ttl', 'states': True,
                             'replies': {'semforge/shapes': {'roots': rows}}}, 'shapes.js')
    assert 'tree' in seen, {k: v for k, v in seen.items() if v and k != 'requests'}
    states = {s['label']: s['collapsibleState'] for s in seen['tree']['states']}
    assert states['iffBaseShacl:CutterShape'] == 1                  # Collapsed: the marker
    assert all(state == 0 for label, state in states.items()
               if label != 'iffBaseShacl:CutterShape')
