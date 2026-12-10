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

"""An sh:in list sent as one text (gh-1352).

The attribute editor's *Change it* prefills the field with the list as
Turtle, and the type page's field with the list's items separated by commas.
Adding a value to either sends the old list back with the new item. The old
list must come back as its items -- not as one quoted text -- and every item
keeps its meaning: a quoted text (also with a comma in it), a typed or
language-tagged literal, a prefixed name, an IRI or a number.
"""

import shutil

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import SH, XSD

from semforge.cooked.tree import add_constraint
from semforge.cooked.typepage import build_type_page
from semforge.package import load

BASE_SHACL = 'https://industryfusion.github.io/contexts/example/v0/base_shacl/'
FILTER = 'https://industryfusion.github.io/contexts/example/v0/base_entities/Filter'
STRENGTH = ['iffBaseEntities:hasStrength']
WC = 'https://industryfusion.github.io/contexts/example/v0/filter_knowledge/'
CARTRIDGE_SHAPE = 'https://industryfusion.github.io/contexts/example/v0/filter_shacl/CartridgeShape'
CARTRIDGE = 'https://industryfusion.github.io/contexts/example/v0/base_entities/FilterCartridge'
WASTE = ['iffFilterEntities:hasWasteclass']


@pytest.fixture
def kms(tmp_path, corpus_path):
    target = tmp_path / 'kms'
    shutil.copytree(corpus_path, target, symlinks=False,
                    ignore=shutil.ignore_patterns('.semforge'))
    return str(target)


def _lists(root):
    graph = Graph().parse(f'{root}/shacl.ttl', format='turtle')
    return [list(graph.items(head)) for head in graph.objects(None, SH['in'])]


def _strength_list(kms, text):
    add_constraint(load(kms), BASE_SHACL + 'FilterShape', STRENGTH, 'sh:in', text)
    row = next(r for r in build_type_page(load(kms), FILTER)['attributes']
               if r['label'] == 'hasStrength')
    return row['inList']['items']


def test_a_turtle_list_and_one_more_value_are_the_lists_items_and_that_value(kms):
    """The case reported: `( "Executing" ), NONE` became one text plus NONE."""
    add_constraint(load(kms), BASE_SHACL + 'FilterShape', STRENGTH, 'sh:in', '( "Executing" ), NONE')
    assert [Literal('Executing'), Literal('NONE')] in _lists(kms)
    assert not any(Literal('( "Executing" )') in found for found in _lists(kms))


@pytest.mark.parametrize('text, expected', [
    # the list first, more values after it
    ('( "a, b" "c" ), d', [Literal('a, b'), Literal('c'), Literal('d')]),
    # a list among other values, and two lists
    ('x, ( "y" ), z', [Literal('x'), Literal('y'), Literal('z')]),
    ('( 1 2 ), ( 3 )', [Literal(1), Literal(2), Literal(3)]),
    # a list alone, written over several lines with a comment
    ('( "p"\n  # a comment\n  "q" )', [Literal('p'), Literal('q')]),
    # only text, as before: a comma separates, a colon in text stays text
    ('Text with: colon, x', [Literal('Text with: colon'), Literal('x')]),
    ('"Executing", NONE', [Literal('Executing'), Literal('NONE')]),
])
def test_a_text_with_a_turtle_list_is_read_as_its_items(kms, text, expected):
    add_constraint(load(kms), BASE_SHACL + 'FilterShape', STRENGTH, 'sh:in', text)
    assert expected in _lists(kms)


def test_a_turtle_list_of_names_gains_a_name(kms):
    """The vocabulary list written as Turtle by *Change it*, with one more value."""
    add_constraint(load(kms), CARTRIDGE_SHAPE, WASTE, 'sh:in', ['iffFilterKnowledge:WC1'])
    add_constraint(load(kms), CARTRIDGE_SHAPE, WASTE, 'sh:in',
                   '( iffFilterKnowledge:WC1 ), iffFilterKnowledge:WC2')
    assert [URIRef(WC + 'WC1'), URIRef(WC + 'WC2')] in _lists(kms)


def test_typed_and_language_tagged_items_keep_their_meaning(kms):
    text = '"20.5"^^xsd:double, "Pumpe"@de, <https://example.org/x>, 10, "a, b"'
    add_constraint(load(kms), BASE_SHACL + 'FilterShape', STRENGTH, 'sh:in', text)
    assert [Literal('20.5', datatype=XSD.double), Literal('Pumpe', lang='de'),
            URIRef('https://example.org/x'), Literal(10), Literal('a, b')] in _lists(kms)


def test_the_type_pages_prefill_writes_the_same_list_again(kms):
    """askList prefills its field with the list's items joined by ', '; sent
    back unchanged, they write the same list, and one more value adds one."""
    items = _strength_list(kms, ['"20.5"^^xsd:double', '"a, b"', '"Pumpe"@de', '7'])
    before = _lists(kms)
    again = _strength_list(kms, ', '.join(items))
    assert again == items
    assert _lists(kms) == before
    more = _strength_list(kms, ', '.join(items) + ', "new"')
    assert more == items + ['"new"']


def test_the_attribute_editors_prefill_writes_the_same_list_again(kms):
    """*Change it* prefills the list as Turtle, `( item item )`."""
    items = _strength_list(kms, ['"20.5"^^xsd:double', '"a, b"', '"Pumpe"@de', '7'])
    turtle = '( ' + ' '.join(items) + ' )'
    assert _strength_list(kms, turtle) == items
    assert _strength_list(kms, turtle + ', 8') == items + ['8']
