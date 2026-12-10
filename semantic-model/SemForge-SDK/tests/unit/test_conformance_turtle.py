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

"""Which Turtle the package check accepts (openspec gh-1328-kms-deployer).

The check parses Turtle with Oxigraph: about forty times faster than rdflib on
a large package, and it accepts and refuses the same files, except for the
cases at the end, which rdflib takes with a warning although they are not
Turtle. Those are refused on purpose: they would break later, when the
package is serialised or compiled.
"""

import pytest

from semforge.package.conformance import Report, _parses

P = ('@prefix ex: <http://example.org/> . '
     '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n')

GOOD = {
    'a plain triple': P + 'ex:a ex:b ex:c .',
    'typed literals': P + 'ex:a ex:b 1, 1.5, 1e3, true, "x"@en, "2"^^xsd:integer .',
    'relative IRIs': P + '<a> ex:b <../c> .',
    'blank nodes and lists': P + 'ex:a ex:b [ ex:c ( 1 2 ) ] .',
    'a unicode escape': P + 'ex:a ex:b "\\u00e9" .',
    'a long string': P + 'ex:a ex:b """multi\nline""" .',
    'an empty file': '',
    'SPARQL-style PREFIX': 'PREFIX ex: <http://example.org/>\nex:a ex:b ex:c .',
    # Ill-typed, but legal Turtle: the value is a SHACL matter, not a syntax one.
    'an ill-typed integer': P + 'ex:a ex:b "abc"^^xsd:integer .',
    'an ill-typed boolean': P + 'ex:a ex:b "maybe"^^xsd:boolean .',
}

BROKEN = {
    'a missing final dot': P + 'ex:a ex:b ex:c',
    'a missing object': P + 'ex:a ex:b .',
    'an undefined prefix': P + 'ex:a nope:b ex:c .',
    'an unterminated string': P + 'ex:a ex:b "abc .',
    'an unbalanced bracket': P + 'ex:a ex:b [ ex:c ex:d .',
    'garbage': 'this is not turtle',
    'a prefix without its dot': '@prefix ex: <http://example.org/>\nex:a ex:b ex:c .',
    'a bad string escape': P + 'ex:a ex:b "\\q" .',
    'a bad language tag': P + 'ex:a ex:b "x"@1-x .',
    'a datatype with an undefined prefix': P + 'ex:a ex:b "1"^^nope:int .',
}

# rdflib accepts these with at most a warning; they are not Turtle.
STRICTER = {
    'a space in an IRI': P + '<http://example.org/a b> ex:b ex:c .',
    'a curly brace in an IRI': P + '<http://example.org/{a}> ex:b ex:c .',
    'an angle bracket in an IRI': P + '<http://example.org/a<b> ex:b ex:c .',
    'a bad unicode escape in an IRI': P + '<http://example.org/\\u00zz> ex:b ex:c .',
    'a bad scheme': P + '<1http://x> ex:b ex:c .',
    'a bad percent encoding': P + '<http://example.org/%zz> ex:b ex:c .',
    'a literal as subject': P + '"x" ex:b ex:c .',
    'a number with two dots': P + 'ex:a ex:b 1.2.3 .',
}


def _check(tmp_path, text):
    path = tmp_path / 'shapes.ttl'
    path.write_text(text, encoding='utf-8')
    report = Report(root=str(tmp_path))
    _parses(report, str(tmp_path), str(path), '.ttl')
    return [str(p) for p in report.problems]


@pytest.mark.parametrize('text', GOOD.values(), ids=GOOD.keys())
def test_turtle_is_accepted(tmp_path, text):
    assert _check(tmp_path, text) == []


@pytest.mark.parametrize('text', {**BROKEN, **STRICTER}.values(), ids={**BROKEN, **STRICTER}.keys())
def test_what_is_not_turtle_is_refused(tmp_path, text):
    problems = _check(tmp_path, text)
    assert len(problems) == 1
    assert problems[0].startswith('shapes.ttl: does not parse: ')


def test_the_problem_says_where(tmp_path):
    problems = _check(tmp_path, P + 'ex:a ex:b ex:c .\nex:d ex:e .')
    assert 'line 3' in problems[0]


def test_a_path_with_a_space_resolves_relative_iris(tmp_path):
    folder = tmp_path / 'with space'
    folder.mkdir()
    assert _check(folder, P + '<a> ex:b <c> .') == []
