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
"""merge_rdf writes the triples `rdfpipe -i ttl -o ttl` wrote, as a reader that keeps lexical forms
(Fuseki's Jena, Oxigraph) reads them."""

import os
import subprocess
import sys

import pyoxigraph
import pytest
import rdflib
import rdflib.compare

import merge_rdf

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TURTLE = pyoxigraph.RdfFormat.TURTLE

FIRST = '''@prefix ex: <http://example.org/a#> .
@prefix : <http://example.org/default-a#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
ex:s ex:p _:b0 , [ ex:q "plain" ] ; ex:r "x"^^xsd:string , "y" , "z"@en .
_:b0 ex:v """long
string""" ; ex:u <rel/iri#frag> ; ex:in :name .
ex:numbers ex:int "042"^^xsd:integer , "+5"^^xsd:integer , 7 ;
    ex:double "80.0e0"^^xsd:double , 1.5e3 ; ex:decimal "080.50"^^xsd:decimal , 2.0 ;
    ex:bool "1"^^xsd:boolean , false ; ex:float "1.0"^^xsd:float ;
    ex:date "2026-01-01T00:00:00Z"^^xsd:dateTime , "2026-01-01T01:00:00+01:00"^^xsd:dateTime ;
    ex:bad "abc"^^xsd:integer ; ex:json "{\\"k\\": [1, 2]}"^^rdf:JSON ; ex:other "q"^^ex:Custom .
ex:list ex:items ( 1 "a" _:b1 ) .
_:b1 ex:name "tail" .
ex:shared ex:in "both files" .
'''

SECOND = '''PREFIX ex: <http://example.org/b#>
PREFIX : <http://example.org/default-b#>
PREFIX a: <http://example.org/a#>
ex:s ex:p _:b0 .
_:b0 ex:v "the second file's _:b0" ; ex:u <rel/other> ; ex:in :name .
a:shared a:in "both files" .
@base <http://example.org/based/> .
<x> ex:p [ ex:q "plain" ] .
'''


@pytest.fixture
def paths(tmp_path):
    result = []
    for name, text in (('first.ttl', FIRST), ('second.ttl', SECOND)):
        path = tmp_path / name
        path.write_text(text)
        result.append(str(path))
    return result


def rdfpipe(paths):
    """What `rdfpipe -i ttl -o ttl` writes: the files parsed into one rdflib graph, serialised as Turtle."""
    graph = rdflib.Graph()
    for path in paths:
        graph.parse(path, format='turtle')
    return graph.serialize(format='turtle', encoding='utf-8')


def canonical(document):
    """The triples a reader that keeps lexical forms gets, blank nodes canonically labelled."""
    dataset = pyoxigraph.Dataset(pyoxigraph.parse(input=document, format=TURTLE))
    dataset.canonicalize(pyoxigraph.CanonicalizationAlgorithm.UNSTABLE)
    return set(dataset)


def test_the_merge_holds_the_triples_rdfpipe_wrote(paths):
    expected, merged = canonical(rdfpipe(paths)), canonical(merge_rdf.merge(paths))
    assert merged == expected
    assert len(merged) > 30


def test_in_either_order(paths):
    paths = list(reversed(paths))
    assert canonical(merge_rdf.merge(paths)) == canonical(rdfpipe(paths))


def test_typed_literals_take_the_form_rdflib_gave_them(paths):
    objects = {str(quad.object) for quad in pyoxigraph.parse(input=merge_rdf.merge(paths), format=TURTLE)}
    xsd = 'http://www.w3.org/2001/XMLSchema#'
    assert f'"42"^^<{xsd}integer>' in objects and f'"042"^^<{xsd}integer>' not in objects
    assert f'"5"^^<{xsd}integer>' in objects
    assert f'"true"^^<{xsd}boolean>' in objects
    assert f'"2026-01-01T00:00:00+00:00"^^<{xsd}dateTime>' in objects
    assert f'"abc"^^<{xsd}integer>' in objects           # not an integer: kept
    assert '"q"^^<http://example.org/a#Custom>' in objects
    assert '"x"' in objects                                # "x"^^xsd:string is "x"


def test_blank_nodes_of_two_files_stay_apart_and_relative_iris_resolve_per_file(paths, tmp_path):
    triples = list(pyoxigraph.parse(input=merge_rdf.merge(paths), format=TURTLE))
    values = {str(t.object.value) for t in triples if t.predicate.value.endswith('#v')}
    assert values == {'long\nstring', "the second file's _:b0"}
    objects = {t.object for t in triples}
    assert pyoxigraph.NamedNode((tmp_path / 'rel/iri').as_uri() + '#frag') in objects
    assert pyoxigraph.NamedNode((tmp_path / 'rel/other').as_uri()) in objects
    assert pyoxigraph.NamedNode('http://example.org/based/x') in {t.subject for t in triples}


def test_a_triple_in_two_files_is_written_once(paths):
    document = merge_rdf.merge(paths)
    assert len(list(pyoxigraph.parse(input=document, format=TURTLE))) == len(canonical(document))
    assert document.count(b'"both files"') == 1


def test_the_output_is_the_same_bytes_every_time(paths):
    assert merge_rdf.merge(paths) == merge_rdf.merge(paths)


def test_the_prefixes_are_the_files_first_ones(paths):
    document = merge_rdf.merge(paths).decode()
    assert '@prefix ex: <http://example.org/a#> .' in document
    assert '@prefix : <http://example.org/default-a#> .' in document
    assert '@prefix a: ' not in document     # http://example.org/a# already has the name ex


def test_strings_and_language_tags_are_read_as_rdf_says_they_are_equal(tmp_path):
    path = tmp_path / 'tags.ttl'
    path.write_text('@prefix ex: <http://example.org/> .\n'
                    '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
                    'ex:s ex:typed "x"^^xsd:string ; ex:tagged "y"@EN .\n')
    merged = merge_rdf.merge([str(path)])
    objects = {quad.object for quad in pyoxigraph.parse(input=merged, format=TURTLE)}
    assert objects == {pyoxigraph.Literal('x'), pyoxigraph.Literal('y', language='en')}
    assert canonical(merged) == canonical(rdfpipe([str(path)]))


@pytest.mark.parametrize('iri', ['http://e/%zz', 'urn:a[b]', 'http://e:x/a'])
def test_a_file_oxigraph_rejects_is_merged_as_rdfpipe_merged_it(paths, tmp_path, capsys, iri):
    # rdflib reads IRIs that Oxigraph's parser refuses; rdfpipe merged such
    # files, so the merge must not stop the build on them.
    path = tmp_path / 'lax.ttl'
    path.write_text(f'@prefix ex: <http://example.org/a#> .\n<{iri}> ex:p "lax" ; ex:q [ ex:r 1 ] .\n')
    merged = rdflib.Graph().parse(data=merge_rdf.merge(paths + [str(path)]), format='turtle')
    expected = rdflib.Graph().parse(data=rdfpipe(paths + [str(path)]), format='turtle')
    assert rdflib.compare.isomorphic(merged, expected)
    assert rdflib.URIRef(iri) in set(merged.subjects())
    assert 'lax.ttl' in capsys.readouterr().err


def test_the_command_writes_to_stdout(paths):
    result = subprocess.run([sys.executable, os.path.join(TOOLS, 'merge_rdf.py'), *paths],
                            check=True, capture_output=True)
    assert result.stdout == merge_rdf.merge(paths)
    usage = subprocess.run([sys.executable, os.path.join(TOOLS, 'merge_rdf.py')], capture_output=True)
    assert usage.returncode == 2


def test_a_syntax_error_stops_the_merge(tmp_path):
    path = tmp_path / 'broken.ttl'
    path.write_text('@prefix ex: <http://e/> . ex:s ex:p "open .\n')
    with pytest.raises(SyntaxError):
        merge_rdf.merge([str(path)])


@pytest.mark.parametrize('lexical', ['12345.678901234567', '0.1234567890123456', '-9.876543210987654e-300',
                                     '1.7976931348623157e308', '3.141592653589793'])
def test_a_double_with_many_digits_reads_back_as_the_same_value(tmp_path, lexical):
    """rdflib wrote six significant digits (%e); the merged knowledge keeps the value (#1341)."""
    path = tmp_path / 'k.ttl'
    path.write_text('@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n'
                    f'<urn:s> <urn:p> "{lexical}"^^xsd:double .\n')
    merged = rdflib.Graph().parse(data=merge_rdf.merge([str(path)]), format='turtle')
    assert next(merged.objects()).toPython() == float(lexical)


def test_a_double_rdflib_wrote_exactly_keeps_its_form(paths):
    """Only a double rdflib's form rounds changes: the others stay as they were written before."""
    objects = {str(quad.object) for quad in pyoxigraph.parse(input=merge_rdf.merge(paths), format=TURTLE)}
    xsd = 'http://www.w3.org/2001/XMLSchema#'
    assert f'"8e+01"^^<{xsd}double>' in objects and f'"1.5e+03"^^<{xsd}double>' in objects
