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

"""
A build is reproducible (openspec gh-1328-kms-deployer).

The KMS deployer decides "unchanged" or "replace" from a fingerprint of the generated SQL, so the same
package must compile to the same files in every process. The compiler mints blank nodes of its own -- the
clones of a node shape applied to a relationship's object, the value shape of a unitCode -- and rows are
numbered in the order of their stringified bindings: a random label gave the same package other
constraint ids in every build.
"""

import os
import subprocess
import sys

import rdflib
from rdflib import BNode

import lib.shacl_properties_to_sql as props

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTEXT = os.path.join(TOOLS, 'tests', 'sql-tests', 'kms-rules', 'test3', 'context.jsonld')

PREFIXES = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix ex: <https://example.org/repro/> .
"""

KNOWLEDGE = PREFIXES + """
ex:Owner a rdfs:Class .
ex:SpecialOwner rdfs:subClassOf ex:Owner .
ex:Status a rdfs:Class .
"""


def flag(name):
    """The OPC UA generator's form of a boolean variable: a scalar, or a list of booleans."""
    return f""" sh:property [ sh:path ex:{name} ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:BlankNode ;
        sh:or ( [ sh:property [ sh:path ngsild:hasValue ; sh:minCount 1 ; sh:maxCount 1 ;
                                sh:nodeKind sh:Literal ; sh:datatype xsd:boolean ] ]
                [ sh:property [ sh:path ngsild:hasValueList ; sh:minCount 1 ; sh:maxCount 1 ;
                                sh:or ( [ sh:nodeKind sh:BlankNode ;
                                          sh:property [ sh:datatype xsd:boolean ;
                                              sh:path ( [ sh:zeroOrMorePath rdf:rest ] rdf:first ) ] ]
                                        [ sh:hasValue () ] ) ] ] ) ] """


# One declaration shape with several sibling property shapes, applied to the object of two relationships of
# two owners: each owner/relationship gets its own clone of all of them. And a unitCode without a value shape.
SHAPES = PREFIXES + f"""
ex:OwnerShape a sh:NodeShape ;
    sh:targetClass ex:Owner ;
    sh:property [ sh:path ex:hasStatus ; sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasObject ; sh:class ex:Status ; sh:node ex:StatusDeclaration ] ] ;
    sh:property [ sh:path ex:hasSpareStatus ; sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasObject ; sh:class ex:Status ; sh:node ex:StatusDeclaration ] ] ;
    sh:property [ sh:path ex:hasLevel ; sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasValue ; sh:nodeKind sh:Literal ; sh:datatype xsd:double ] ;
        sh:property [ sh:path ngsild:unitCode ; sh:in ( "MTR" "CMT" ) ] ] .
ex:StatusDeclaration a sh:NodeShape ;
    {flag('hasFlagA')} ; {flag('hasFlagB')} ; {flag('hasFlagC')} ;
    {flag('hasFlagD')} ; {flag('hasFlagE')} .
"""


def build(root, seed):
    """Compile SHAPES in a process of its own with the given hash seed; return every generated file."""
    out = root / f'build-{seed}'
    (out / 'output').mkdir(parents=True)
    subprocess.run([sys.executable, os.path.join(TOOLS, 'create_sql_checks_from_shacl.py'), '-c', CONTEXT,
                    str(root / 'shacl.ttl'), str(root / 'knowledge.ttl')],
                   cwd=out, check=True, capture_output=True,
                   env=dict(os.environ, PYTHONPATH=TOOLS, PYTHONHASHSEED=str(seed)))
    return {name: (out / 'output' / name).read_bytes() for name in sorted(os.listdir(out / 'output'))}


def test_the_same_package_compiles_to_the_same_files_in_every_process(tmp_path):
    (tmp_path / 'shacl.ttl').write_text(SHAPES)
    (tmp_path / 'knowledge.ttl').write_text(KNOWLEDGE)
    first, second, third = (build(tmp_path, seed) for seed in (1, 2, 3))
    assert first, 'the build wrote nothing'
    assert b'urn:shacl2flink:node-check:' in b''.join(first.values()), 'no node-check clone was compiled'
    for other in (second, third):
        assert sorted(other) == sorted(first)
        assert [name for name in first if first[name] != other[name]] == []


def test_a_clone_is_labelled_after_the_node_it_copies():
    """The label follows the original's, so clones sort as their originals do, which the parser numbers in
    document order; a second clone of the same node gets the next free serial."""
    g = rdflib.Graph()
    g.parse(data=SHAPES, format='turtle')
    g.parse(data=KNOWLEDGE, format='turtle')
    original = next(iter(sorted(g.objects(rdflib.URIRef('https://example.org/repro/StatusDeclaration'),
                                          rdflib.namespace.SH.property), key=str)))
    first = props.clone_shape_node(g, original, {})
    second = props.clone_shape_node(g, original, {})
    assert isinstance(first, BNode) and isinstance(second, BNode)
    assert (str(first), str(second)) == (f'{original}c0', f'{original}c1')
    assert props.clone_shape_node(g, rdflib.URIRef('https://example.org/repro/x'), {}) == \
        rdflib.URIRef('https://example.org/repro/x')


def test_a_minted_label_skips_the_ones_the_graph_holds():
    g = rdflib.Graph()
    g.add((BNode('nc0'), rdflib.RDF.type, rdflib.namespace.SH.PropertyShape))
    assert str(props.stable_bnode(g, BNode('n'))) == 'nc1'


def test_an_iri_origin_gives_a_plain_label():
    g = rdflib.Graph()
    label = str(props.stable_bnode(g, rdflib.URIRef('https://example.org/repro/shape')))
    assert label.startswith('u') and label.endswith('c0') and ':' not in label and '/' not in label
    assert label == str(props.stable_bnode(rdflib.Graph(), rdflib.URIRef('https://example.org/repro/shape')))
