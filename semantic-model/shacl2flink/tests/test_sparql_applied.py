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
A SPARQL constraint of a shape with a target is named where another shape
passes other nodes to that shape (openspec shacl2flink/sparql-expressions,
gh-1485): whole builds with both methods, compared with pySHACL.
"""
import json

import pyshacl
import pytest
import rdflib
from rdflib.namespace import SH

import check_queries
import test_sparql_semantics as semantics
from test_sparql_ladder_fallback import alerts, compile_kms, platform, sparql  # noqa: F401
from test_sparql_left_out import MODEL

EX = semantics.EX
HELD = sparql('$this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 6)')
RDFS = '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'


def held(target='Machine', name='HeldShape'):
    return f'ex:{name} a sh:NodeShape ; sh:targetClass ex:{target} ; {HELD} .\n'


def first(reference, target='Robot', name='FirstShape'):
    return f'ex:{name} a sh:NodeShape ; sh:targetClass ex:{target} ; {reference} .\n'


def between(reference):
    return f'ex:BetweenShape a sh:NodeShape ; {reference} .\n'


def values(reference, kind='sh:class ex:Machine ; '):
    """A shape that passes the object of a relationship on."""
    return f'sh:property [ sh:path ex:hasPart ; sh:minCount 0 ; sh:nodeKind sh:BlankNode ; sh:property [ ' \
        f'sh:path ngsild:hasObject ; sh:minCount 1 ; sh:nodeKind sh:IRI ; {kind}{reference} ] ]'


NODE = 'sh:node ex:HeldShape'
ONE = f'<{EX}FirstShape> applies it with '
NAMED = {
    # Applied by another shape with other nodes
    'node': (first(NODE) + held(), (ONE + 'sh:node to', f'class <{EX}Robot>', 'further sh:targetClass')),
    'and': (first('sh:and ( ex:HeldShape )') + held(), (ONE + 'sh:and to', 'further sh:targetClass')),
    'other-target': ('ex:FirstShape a sh:NodeShape ; sh:targetNode <urn:r:2> ; ' + NODE + ' .\n' + held(),
                     (ONE + 'sh:node to nodes whose class is not known', 'further sh:targetClass')),
    'a-superclass': (first(NODE, 'Machine') + held('Press'), (ONE, f'class <{EX}Machine>')),
    # A connective decides with it
    **{name: (first(reference, 'Machine') + held(), (ONE + f'sh:{name} to', f'and sh:{name} needs its result'))
       for name, reference in (('or', 'sh:or ( ex:HeldShape )'), ('xone', 'sh:xone ( ex:HeldShape )'),
                               ('not', 'sh:not ex:HeldShape'))},
    'qualifiedValueShape': (first(values('sh:qualifiedValueShape ex:HeldShape ; sh:qualifiedMinCount 1')) + held(),
                            ('sh:qualifiedValueShape needs its result',)),
    # A connective further up
    'not-node': (first('sh:not ex:BetweenShape', 'Machine') + between(NODE) + held(),
                 (ONE + 'sh:not, sh:node to', 'sh:not needs its result')),
    'or-and': (first('sh:or ( ex:BetweenShape )', 'Machine') + between('sh:and ( ex:HeldShape )') + held(),
               (ONE + 'sh:or, sh:and to', 'sh:or needs its result')),
    'xone-property': (first('sh:xone ( ex:BetweenShape )', 'Machine') + between(values(NODE)) + held(),
                      ('sh:xone needs its result',)),
    # The class of the values
    'values': (first(values(NODE, ''), 'Machine') + held(),
               (ONE + 'sh:property, sh:property, sh:node to nodes whose class is not known',)),
}


def named(said, shape='HeldShape'):
    return said.count('would be left out') == 1 and f'of <{EX}{shape}>' in said


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
@pytest.mark.parametrize('case', list(NAMED))
def test_the_build_stops_and_names_both_shapes(platform, capsys, case, engine):  # noqa: F811
    """Scenarios "Applied by another shape with other nodes", "A connective decides with it", "A connective further
    up" and "The class of the values"."""
    shapes, expected = NAMED[case]
    status, said, _ = compile_kms(platform[0], f'applied-{engine}-{case}', shapes, engine, capsys)
    assert status == 1 and named(said), said
    for text in expected:
        assert text in said, said
    assert ('further sh:targetClass' in said) == ('needs its result' not in said), said


COVERED = {
    'same-class': first(NODE, 'Machine') + held(),
    'and': first('sh:and ( ex:HeldShape )', 'Machine') + held(),
    'one-of-two-targets': first(NODE) + held().replace('ex:Machine ;', 'ex:Machine , ex:Robot ;'),
    'values': first(values(NODE), 'Machine') + held(),
    'in-between': first('sh:node ex:BetweenShape', 'Machine') + between(NODE) + held(),
    'not-applied-by-one-that-takes-effect': between(NODE) + held(),
    'the-applying-shape-is-off': first(NODE + ' ; sh:deactivated true') + held(),
    'a-circle': first(NODE, 'Machine') + held().replace(HELD, HELD + ' ; sh:node ex:FirstShape'),
}


@pytest.mark.parametrize('case', list(COVERED))
def test_nodes_that_are_checked_anyway_are_not_named(case):
    """Scenarios "The same class", "The class of the values" and "Through a shape in between"; also without an end."""
    assert left(COVERED[case]) == []


def left(shapes, knowledge=semantics.KNOWLEDGE):
    from lib import sparql_nodes
    return sparql_nodes.left_out(rdflib.Graph().parse(data=semantics.SHAPES + shapes, format='turtle'),
                                 rdflib.Graph().parse(data=knowledge, format='turtle'))


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
def test_the_same_class_builds_and_raises(platform, capsys, engine):  # noqa: F811
    """Scenario "The same class"."""
    status, said, output = compile_kms(platform[0], f'same-{engine}', COVERED['same-class'], engine, capsys)
    assert status == 0, said
    assert raised(platform, output, engine) == {'urn:m:1', 'urn:m:2', 'urn:m:3', 'urn:m:4'}


def raised(platform, output, engine):  # noqa: F811
    return {one for one, event, severity, _ in alerts(platform, output, engine == 'ladder')
            if 'HeldShape' in event and severity != 'ok'}


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
@pytest.mark.parametrize('where, kind, entity', [('knowledge', 'Press', 'urn:m:4'), ('shapes', 'Robot', 'urn:r:2')])
def test_a_subclass_is_checked(platform, capsys, engine, where, kind, entity):  # noqa: F811
    """Scenario "A subclass": the knowledge alone declares ex:Press, the shapes alone ex:Robot."""
    assert f'ex:{kind} a owl:Class ; rdfs:subClassOf' in semantics.KNOWLEDGE or where == 'shapes'
    shapes = first(NODE, kind) + held() + (f'ex:{kind} {RDFS} ex:Machine .\n' if where == 'shapes' else '')
    status, said, output = compile_kms(platform[0], f'subclass-{where}-{engine}', shapes, engine, capsys)
    assert status == 0, said
    assert entity in raised(platform, output, engine)


def test_several_shapes_are_named_once():
    """Scenario "Several shapes apply it"."""
    (found,) = left(first(NODE) + first('sh:and ( ex:HeldShape )', 'Part', 'SecondShape') + held())
    assert f'<{EX}FirstShape> applies it with sh:node' in found.reason
    assert f'<{EX}SecondShape> applies it with sh:and' in found.reason
    assert f'sh:targetClass of the shape, <{EX}Part> and <{EX}Robot>,' in found.reason


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
@pytest.mark.parametrize('case', ['node', 'and'])
def test_the_way_out_of_the_message(platform, capsys, case, engine):  # noqa: F811
    """With the further sh:targetClass the package builds, and the node that was not checked raises the alert."""
    shapes = NAMED[case][0].replace('sh:targetClass ex:Machine ;', 'sh:targetClass ex:Machine , ex:Robot ;')
    status, said, output = compile_kms(platform[0], f'way-out-{engine}-{case}', shapes, engine, capsys)
    assert status == 0, said
    assert 'urn:r:2' in raised(platform, output, engine)


DATA = '''@prefix ex: <https://example.org/> . @prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
ex:one a ex:%s ; ex:speed [ ngsild:hasValue %d ] ; ex:hasPart [ ngsild:hasObject ex:part ] .
ex:part a ex:Machine ; ex:speed [ ngsild:hasValue %d ] .
'''


@pytest.mark.parametrize('case', [case for case in NAMED if case not in ('other-target', 'a-superclass')])
def test_pyshacl_lets_the_constraint_decide(case):
    """Whether the applying shape is violated depends on the constraint alone: the two data sets differ in the speed."""
    shapes = rdflib.Graph().parse(data=semantics.SHAPES + NAMED[case][0], format='turtle')
    target = str(shapes.value(rdflib.URIRef(EX + 'FirstShape'), SH.targetClass)).split('/')[-1]

    def violated(speed):
        report = pyshacl.validate(rdflib.Graph().parse(data=DATA % (target, speed, speed), format='turtle'),
                                  shacl_graph=shapes, advanced=True)[1]
        return any(report.value(one, SH.sourceShape) != rdflib.URIRef(EX + 'HeldShape')
                   for one in report.subjects(SH.focusNode, None))
    assert violated(20) != violated(1)


@pytest.mark.parametrize('case', ['node', 'not-node'])
def test_the_check_names_the_same_without_a_build(platform, capsys, case):  # noqa: F811
    _, built, _ = compile_kms(platform[0], f'applied-check-{case}', NAMED[case][0], 'classic', capsys)
    path = str(platform[0] / f'applied-check-{case}' / 'shacl.ttl')
    knowledge = str(platform[0] / 'knowledge.ttl')
    assert check_queries.main([path], knowledgefile=knowledge) == 1
    reason = next(line for line in built.splitlines() if 'problem :' in line)
    assert reason in capsys.readouterr().out.splitlines()
    assert check_queries.main([path], as_json=True, knowledgefile=knowledge) == 1
    (found,) = json.loads(capsys.readouterr().out)
    assert found['shape'] == f'{EX}HeldShape' and found['reason'] in reason


def test_the_check_reads_the_subclasses_of_the_knowledge(platform, capsys):  # noqa: F811
    compile_kms(platform[0], 'applied-check-press', first(NODE, 'Press') + held(), 'classic', capsys)
    path = str(platform[0] / 'applied-check-press' / 'shacl.ttl')
    assert check_queries.main([path], knowledgefile=str(platform[0] / 'knowledge.ttl')) == 0
    assert check_queries.main([path]) == 1
    makefile = (MODEL / 'shacl2flink' / 'Makefile').read_text()
    assert 'check_queries.py $(SHACL) --knowledge $(KNOWLEDGE)' in makefile
