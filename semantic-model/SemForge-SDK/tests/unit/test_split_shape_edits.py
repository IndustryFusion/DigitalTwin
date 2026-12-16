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

"""Editing a shape that is written in several statements, or several files (#1476).

Every function that edits an attribute's constraints is run on a shape whose
parts stand in two statements of one file and in two files: it changes the one
place the path stands in, and nothing else. Where the path stands in both, it is
refused, every place is named, and no file is changed.
"""

import os

import pytest
import rdflib
from click.testing import CliRunner
from rdflib.namespace import SH

from semforge.cli import cli
from semforge.cooked import (constrain, expression, merge, rename, severity, shapedelete, shapes, sparqlbench,
                             switchedoff, tree, units, valueforms)
from semforge.cooked.places import SeveralPlaces, places
from semforge.cooked.typepage import build_type_page
from semforge.errors import PackageError
from semforge.package import load

SHAPE = 'https://example.org/demo/shapes/MachineShape'
ENTITIES = rdflib.Namespace('https://example.org/demo/entities/')
VALUE = rdflib.URIRef('https://uri.etsi.org/ngsi-ld/hasValue')
FIRST, SECOND = 'demoEntities:hasTemperature', 'demoEntities:hasPressure'

PRESSURE = """
demoShacl:MachineShape sh:property [ sh:path demoEntities:hasPressure ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasValue ;
                sh:minCount 1 ;
                sh:maxCount 1 ;
                sh:datatype xsd:double ;
                sh:maxInclusive 10.0 ] ] .
"""
# The temperature a second time, its terms written with another prefix.
AGAIN = """
@prefix e: <https://example.org/demo/entities/> .
demoShacl:MachineShape sh:property [ sh:path e:hasTemperature ;
        sh:maxCount 1 ;
        sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 90.0 ] ] .
"""
KNOWLEDGE = """
demoEntities:hasPressure a owl:DatatypeProperty ;
    rdfs:domain demoEntities:Machine ;
    rdfs:range ngsild:Property .
"""


def build(tmp_path, monkeypatch, files, *more):
    """A fresh package whose shape goes on in `more`: in the same file, or in a second one."""
    monkeypatch.chdir(tmp_path)
    made = CliRunner().invoke(cli, ['new', 'demo', '--namespace', 'https://example.org/demo/'])
    assert made.exit_code == 0, made.output
    root = tmp_path / 'demo'
    (root / 'knowledge.ttl').write_text((root / 'knowledge.ttl').read_text() + KNOWLEDGE)
    written = root / 'shacl.ttl'
    text = written.read_text()
    if files == 1:
        written.write_text(text + ''.join(more))
    else:
        (root / 'shacl').mkdir()
        written.rename(root / 'shacl' / 'a.ttl')
        prefixes = ''.join(line + '\n' for line in text.splitlines() if line.startswith('@prefix'))
        (root / 'shacl' / 'b.ttl').write_text(prefixes + ''.join(more))
    return str(root)


def contents(root):
    found = {}
    for where, _, names in os.walk(root):
        if '.semforge' not in where:
            for name in names:
                with open(os.path.join(where, name), encoding='utf-8') as handle:
                    found[os.path.relpath(os.path.join(where, name), root)] = handle.read()
    return found


def constraints(root, attribute):
    """{(layer, parameter): value} of the attribute's constraints, from the graph."""
    g = load(root).shapes
    out = {}
    for prop in g.objects(rdflib.URIRef(SHAPE), SH.property):
        if g.value(prop, SH.path) != ENTITIES[attribute.split(':')[1]]:
            continue
        for layer, node in [('attribute', prop)] + [('value', n) for n in g.objects(prop, SH.property)]:
            for p, o in g.predicate_objects(node):
                if p not in (SH.path, SH.property):
                    out[layer, str(p).rpartition('#')[2]] = str(o).rpartition('#')[2] or str(o)
    return out


# Every function that edits an attribute's constraints: what it is called with, and what it changes.
EDITS = {
    'apply_edit': (lambda p, a: tree.apply_edit(p, SHAPE, [a], 'sh:maxCount', '3'),
                   {('attribute', 'maxCount'): '3'}),
    'apply_edit on the value': (
        lambda p, a: tree.apply_edit(p, SHAPE, [a, 'ngsild:hasValue'], 'sh:maxInclusive', '5.0'),
        {('value', 'maxInclusive'): '5.0'}),
    'remove_constraint': (lambda p, a: tree.remove_constraint(p, SHAPE, [a], 'sh:maxCount'),
                          {('attribute', 'maxCount'): None}),
    'add_constraint': (lambda p, a: tree.add_constraint(p, SHAPE, [a], 'sh:minInclusive', '-5.0'),
                       {('value', 'minInclusive'): '-5.0'}),
    'add_constraint on the attribute': (
        lambda p, a: tree.add_constraint(p, SHAPE, [a], 'sh:maxCount', '4', layer='attribute'),
        {('attribute', 'maxCount'): '4'}),
    'override_constraint': (lambda p, a: tree.override_constraint(p, SHAPE, [a], 'sh:maxCount', '2'),
                            {('attribute', 'maxCount'): '2'}),
    'edit_attribute presence': (
        lambda p, a: constrain.edit_attribute(p, SHAPE, [a], presence='optional'),
        {('attribute', 'minCount'): '0'}),
    'edit_attribute counts': (
        lambda p, a: constrain.edit_attribute(p, SHAPE, [a], counts={'min': 2, 'max': 5}),
        {('attribute', 'minCount'): '2', ('attribute', 'maxCount'): '5'}),
    'edit_attribute presence and value': (
        lambda p, a: constrain.edit_attribute(p, SHAPE, [a], presence='optional',
                                              value={'datatype': 'xsd:integer'}),
        {('attribute', 'minCount'): '0', ('value', 'datatype'): 'integer'}),
    'set_type': (lambda p, a: valueforms.set_type(p, SHAPE, [a], {'datatype': 'xsd:integer'}),
                 {('value', 'datatype'): 'integer'}),
    'edit_value': (
        lambda p, a: valueforms.edit_value(p, SHAPE, [a], {'op': 'addform', 'kind': 'Relationship'}),
        None),
    'write_layer': (lambda p, a: expression.write_layer(
        p, SHAPE, [a], expression.Op('and', (expression.Leaf((('sh:datatype', 'xsd:integer'),)),))),
        {('value', 'datatype'): 'integer', ('value', 'minInclusive'): None, ('value', 'maxInclusive'): None}),
    'set_units': (lambda p, a: units.set_units(p, SHAPE, [a], ['CEL'], required=True), None),
    'set_severity': (lambda p, a: severity.set_severity(p, SHAPE, path=[a], severity=str(SH.Warning)),
                     {('attribute', 'severity'): 'Warning'}),
    'remove_property_group': (lambda p, a: constrain.remove_property_group(p, SHAPE, [a]), 'gone'),
}


@pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])
@pytest.mark.parametrize('attribute', [FIRST, SECOND], ids=['in the first', 'in the second'])
@pytest.mark.parametrize('name', EDITS)
def test_the_edit_lands_where_the_path_stands(tmp_path, monkeypatch, files, attribute, name):
    root = build(tmp_path, monkeypatch, files, PRESSURE)
    edit, expected = EDITS[name]
    other = SECOND if attribute == FIRST else FIRST
    before, files_before = constraints(root, attribute), contents(root)
    kept = constraints(root, other)
    assert before and kept

    edit(load(root), attribute)

    after = constraints(root, attribute)
    if expected == 'gone':
        assert after == {}
    elif expected is not None:
        wanted = {**before, **expected}
        assert after == {k: v for k, v in wanted.items() if v is not None}
    assert constraints(root, other) == kept
    changed = [p for p, text in contents(root).items() if files_before.get(p) != text]
    assert changed == [places_file(files, attribute)]


def places_file(files, attribute):
    return 'shacl.ttl' if files == 1 else f'shacl/{"a" if attribute == FIRST else "b"}.ttl'


@pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])
@pytest.mark.parametrize('name', EDITS)
def test_a_path_in_both_is_refused_and_nothing_is_written(tmp_path, monkeypatch, files, name):
    root = build(tmp_path, monkeypatch, files, PRESSURE, AGAIN)
    before = contents(root)
    with pytest.raises(SeveralPlaces) as refused:
        EDITS[name][0](load(root), FIRST)
    assert contents(root) == before
    chain = [FIRST, 'ngsild:hasValue'] if name.endswith('on the value') else [FIRST]
    found = places(load(root), SHAPE, chain)
    assert len(found) == 2
    for place in found:
        assert f'{os.path.relpath(place.path, root)}:{place.line}' in str(refused.value)
        # The line really is where the property shape starts.
        assert 'sh:property [' in place.text.splitlines()[place.line - 1]


def test_a_value_that_stands_twice_is_refused_before_the_presence_is_written(tmp_path, monkeypatch):
    """An action of several edits: the attribute stands once, its value layer twice."""
    root = build(tmp_path, monkeypatch, 1, PRESSURE.replace(
        'sh:maxInclusive 10.0 ]',
        'sh:maxInclusive 10.0 ] ,\n            [ sh:path ngsild:hasValue ; sh:minInclusive 0.0 ]'))
    before = contents(root)
    with pytest.raises(SeveralPlaces):
        constrain.edit_attribute(load(root), SHAPE, [SECOND], presence='optional',
                                 value={'datatype': 'xsd:integer'})
    assert contents(root) == before


def test_a_path_the_shape_does_not_have_is_still_not_there(tmp_path, monkeypatch):
    root = build(tmp_path, monkeypatch, 2, PRESSURE)
    with pytest.raises(Exception, match='no property shape at demoEntities:hasNothing'):
        tree.apply_edit(load(root), SHAPE, ['demoEntities:hasNothing'], 'sh:maxCount', '3')


# --- what the editor shows ------------------------------------------------------------------------

@pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])
def test_the_tree_shows_every_statement(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, PRESSURE, AGAIN)
    package = load(root)
    for node in (tree.shape_node(package, SHAPE),
                 next(c for t in tree.build_tree(package) if t.label == 'Machine' for c in t.children)):
        rows = [c for c in node.children if c.kind == 'attribute']
        assert [c.label for c in rows] == ['hasState', 'hasTemperature', 'hasPressure', 'hasTemperature']
        assert node.detail == '4 attribute(s)'
        for row in rows:
            path, _, line = row.defined_at.rpartition(':')
            with open(path, encoding='utf-8') as handle:
                assert row.detail in handle.read().splitlines()[int(line) - 1]


@pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])
def test_sparql_constraints_of_every_statement_are_listed(tmp_path, monkeypatch, files):
    query = ('\ndemoShacl:MachineShape sh:sparql [ a sh:SPARQLConstraint ; sh:message "{0}" ;\n'
             '    sh:select "SELECT $this WHERE {{ FILTER(1 = 0) }} # {0}" ] .\n')
    root = build(tmp_path, monkeypatch, files, query.format('one'), query.format('two'))
    found = sparqlbench.holders(load(root), SHAPE)
    assert [h['message'] for h in found] == ['one', 'two']
    severity.set_severity(load(root), SHAPE, holder=0, severity=str(SH.Warning))
    assert [h['severity'] for h in sparqlbench.holders(load(root), SHAPE)] == ['sh:Warning', '']


@pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])
def test_the_type_page_says_what_each_place_says(tmp_path, monkeypatch, files):
    """One row with what holds in all, and each place beneath it with its own
    value -- readable, though an edit of either is refused."""
    root = build(tmp_path, monkeypatch, files, PRESSURE,
                 AGAIN.replace('e:hasTemperature', 'demoEntities:hasTemperature'))
    page = build_type_page(load(root), str(ENTITIES.Machine))
    row = next(a for a in page['attributes'] if a['label'] == 'hasTemperature')
    assert (row['presence'], row['value'], row['valueEditable']) == ('required · one', 'number · 0 – 90', False)
    assert [(c['presence'], c['value']) for c in row['contributions']] == \
        [('required · one', 'number · 0 – 120'), ('optional', '≤ 90')]
    assert all('constrained in 2 places' in c['valueLocked'] for c in row['contributions'])
    assert next(a for a in page['attributes'] if a['label'] == 'hasPressure')['valueEditable']


# --- what is edited on the shape itself -----------------------------------------------------------

OTHER = """
demoShacl:OtherShape a sh:NodeShape ;
    sh:targetClass demoEntities:Machine ;
    sh:property [ sh:path demoEntities:hasState ; sh:maxCount 1 ] .
"""
OFF = '\ndemoShacl:MachineShape sh:deactivated true .\n'
both = pytest.mark.parametrize('files', [1, 2], ids=['two statements', 'two files'])


@both
def test_a_target_is_removed_from_the_statement_that_says_it(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, PRESSURE)
    shapes.remove_target(load(root), SHAPE, 'class', str(ENTITIES.Machine))
    graph = load(root).shapes
    assert (rdflib.URIRef(SHAPE), SH.targetClass, None) not in graph
    assert len(list(graph.objects(rdflib.URIRef(SHAPE), SH.property))) == 3


@both
@pytest.mark.parametrize('again', [
    'demoShacl:MachineShape sh:targetClass demoEntities:Machine .',
    'demoShacl:MachineShape sh:targetClass demoEntities:Entity , demoEntities:Machine .',
    '<https://example.org/demo/shapes/MachineShape> '
    '<http://www.w3.org/ns/shacl#targetClass> <https://example.org/demo/entities/Machine> .',
], ids=['alike', 'in a list', 'in full IRIs'])
def test_a_target_said_twice_is_not_removed_from_one(tmp_path, monkeypatch, files, again):
    """Taken out of one, the other statement would still select it."""
    root = build(tmp_path, monkeypatch, files, f'\n{again}\n')
    before = contents(root)
    with pytest.raises(PackageError, match=r'in 2 statements \(shacl\S+:\d+, shacl\S+:\d+\)'):
        shapes.remove_target(load(root), SHAPE, 'class', str(ENTITIES.Machine))
    assert contents(root) == before


@both
def test_a_target_another_statement_says_is_not_added_again(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, '\ndemoShacl:MachineShape sh:targetClass demoEntities:Entity .\n')
    before = contents(root)
    with pytest.raises(PackageError, match='already selects that'):
        shapes.add_target(load(root), SHAPE, 'class', str(ENTITIES.Entity))
    assert contents(root) == before


@both
def test_renaming_the_shape_renames_every_statement(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, PRESSURE)
    rename.rename_shape(load(root), SHAPE, 'PressShape')
    graph = load(root).shapes
    assert (rdflib.URIRef(SHAPE), None, None) not in graph
    renamed = {s for s in graph.subjects(SH.property) if 'PressShape' in str(s)}
    assert len(renamed) == 1 and len(list(graph.objects(renamed.pop(), SH.property))) == 3


@both
@pytest.mark.parametrize('split_into', [True, False], ids=['into the split one', 'the split one'])
def test_merging_a_split_shape_is_refused_naming_its_statements(tmp_path, monkeypatch, files, split_into):
    root = build(tmp_path, monkeypatch, files, PRESSURE, OTHER)
    before, other = contents(root), SHAPE.replace('Machine', 'Other')
    source, into = (other, SHAPE) if split_into else (SHAPE, other)
    with pytest.raises(PackageError, match=r'MachineShape is written in 2 statements \(shacl\S+:\d+, shacl\S+:\d+\)'):
        merge.merge_shape(load(root), source, into)
    assert contents(root) == before


@both
def test_a_split_shape_is_deleted_by_hand(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, PRESSURE)
    before = contents(root)
    with pytest.raises(PackageError, match='more than one statement'):
        shapedelete.delete_shape(load(root), SHAPE, asserts=True, cases=True)
    assert contents(root) == before


@both
def test_switch_on_finds_the_statement_that_switches_off(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, OFF.replace(' sh:deactivated', ' a sh:NodeShape ; sh:deactivated'),
                 PRESSURE)
    switchedoff.switch_on(load(root), SHAPE)
    assert (None, SH.deactivated, None) not in load(root).shapes


@both
def test_switch_on_is_refused_when_it_would_stay_off(tmp_path, monkeypatch, files):
    root = build(tmp_path, monkeypatch, files, OFF, PRESSURE, OFF)
    before = contents(root)
    with pytest.raises(PackageError, match='written in 2 places'):
        switchedoff.switch_on(load(root), SHAPE)
    assert contents(root) == before


@both
def test_what_is_added_to_the_shape_leaves_every_statement_as_it_was(tmp_path, monkeypatch, files):
    for add in (lambda p: shapes.add_target(p, SHAPE, 'class', str(ENTITIES.Entity)),
                lambda p: sparqlbench.add_constraint(p, SHAPE, 'a message')):
        (tmp_path / 'one').mkdir(exist_ok=True)
        where = tmp_path / 'one' / str(len(os.listdir(tmp_path / 'one')))
        where.mkdir()
        root = build(where, monkeypatch, files, PRESSURE)
        before = {a: constraints(root, a) for a in (FIRST, SECOND)}
        add(load(root))
        assert {a: constraints(root, a) for a in (FIRST, SECOND)} == before
