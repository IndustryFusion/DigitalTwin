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
No SPARQL constraint or rule is left out silently (openspec
shacl2flink/sparql-expressions, gh-1464): whole builds with both methods on the
data of tests/test_sparql_semantics.py, and the check without a build.
"""
import json
from pathlib import Path

import pytest
import rdflib
from rdflib.namespace import SH

import check_queries
from lib import sparql_nodes
import test_sparql_semantics as semantics
from test_sparql_ladder_fallback import FAST, UNION, compile_kms, coverage, platform, sparql  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT.parent
EX = semantics.EX
RULE = '''sh:rule [ a sh:SPARQLRule ; sh:construct """PREFIX ex: <https://example.org/>
PREFIX ngsild: <https://uri.etsi.org/ngsi-ld/>
CONSTRUCT { $this ex:note [ ngsild:hasValue ?v ] } WHERE { $this ex:speed [ ngsild:hasValue ?v ] }""" ]'''
CONSTRAINT = sparql(FAST)
NO_MESSAGE = CONSTRAINT.replace('sh:message "found" ; ', '')
CLASS = 'sh:targetClass ex:Machine'
NODE = 'sh:targetNode <urn:m:1>'
SPARQL_TARGET = 'sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this WHERE { ?this a <https://example.org/M> }" ]'
VALUE = 'sh:minCount 1 ; sh:property [ sh:path ngsild:hasValue ; sh:minInclusive 1 ]'
A_CLASS = 'a sh:NodeShape , <http://www.w3.org/2000/01/rdf-schema#Class>'
AN_OWL_CLASS = 'a sh:NodeShape , <http://www.w3.org/2002/07/owl#Class>'

TARGETS = {
    'node': (f'ex:LeftShape a sh:NodeShape ; {NODE} ; %s .', ('sh:targetNode <urn:m:1>',)),
    'objects-of': ('ex:LeftShape a sh:NodeShape ; sh:targetObjectsOf ex:hasPart ; %s .',
                   (f'sh:targetObjectsOf <{EX}hasPart>',)),
    'sparql-target': (f'ex:LeftShape a sh:NodeShape ; {SPARQL_TARGET} ; %s .', ('target sh:target',)),
    'implicit': (f'ex:LeftShape {A_CLASS} ; %s .', ('implicit class target',)),
    'implicit-owl': (f'ex:LeftShape {AN_OWL_CLASS} ; %s .', ('implicit class target',)),
    # One of two targets
    'class-and-node': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; {NODE} ; %s .', ('sh:targetNode <urn:m:1>',)),
    'class-and-sparql-target': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; {SPARQL_TARGET} ; %s .',
                                ('target sh:target',)),
    # A form that is not read
    'no-type': (f'ex:LeftShape {CLASS} ; %s .', ('type sh:NodeShape',)),
}
CASES = {f'{kind}-{name}': (shapes % held, said) for kind, held in (('constraint', CONSTRAINT), ('rule', RULE))
         for name, (shapes, said) in TARGETS.items()}
CASES.update({
    'no-message': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; {NO_MESSAGE} .', ('no sh:message of its own',)),
    'message-of-the-shape': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; sh:message "m" ; {NO_MESSAGE} .',
                             ('no sh:message of its own',)),
    'no-select': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; sh:sparql [ sh:message "x" ; sh:ask "ASK {{ }}" ] .',
                  ('no sh:select', 'sh:sparql of')),
    'triple-rule': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; sh:rule [ a sh:TripleRule ; sh:subject sh:this ; '
                    'sh:predicate ex:a ; sh:object ex:b ] .', ('no sh:construct', 'sh:rule of')),
    # Reached through another shape
    **{f'by-{name}': (f'ex:OwnerShape a sh:NodeShape ; {CLASS} ; {reference} . '
                      f'ex:LeftShape a sh:NodeShape ; {CONSTRAINT} .', ('has no target', f'<{EX}OwnerShape>', said))
       for name, reference, said in (('node', 'sh:node ex:LeftShape', 'sh:node'),
                                     ('and', 'sh:and ( ex:LeftShape )', 'sh:and'),
                                     ('not', 'sh:not ex:LeftShape', 'sh:not'))},
    # A property shape that compiles otherwise
    'property': (f'ex:LeftShape a sh:NodeShape ; {CLASS} ; sh:property [ sh:path ex:speed ; {VALUE} ; {CONSTRAINT} ] .',
                 ('property shape', f'<{EX}speed>')),
})


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
@pytest.mark.parametrize('case', list(CASES))
def test_the_build_stops_and_names_it(platform, capsys, case, engine):  # noqa: F811
    """Scenarios "A target that is not compiled", "A SPARQL target alone", "One of two targets", "Reached through
    another shape", "A form that is not read"; and a property shape."""
    shapes, expected = CASES[case]
    status, said, output = compile_kms(platform[0], f'left-{engine}-{case}', shapes + '\n', engine, capsys)
    assert status == 1, said
    assert f'of <{EX}LeftShape>' in said and 'left out' in said, said
    for text in expected:
        assert text in said, said
    assert said.count('would be left out') == 1, said
    assert not (output / 'shacl-validation.yaml').exists()


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
def test_all_of_them_in_one_build(platform, capsys, engine):  # noqa: F811
    """Scenario "Several at once"."""
    shapes = f'ex:OneShape a sh:NodeShape ; {NODE} ; {CONSTRAINT} .\nex:TwoShape a sh:NodeShape ; {CLASS} ; ' \
        f'{NO_MESSAGE} .\nex:ThreeShape a sh:NodeShape ; {CLASS} ; {sparql(UNION)} .\n'
    status, said, _ = compile_kms(platform[0], f'several-{engine}', shapes, engine, capsys)
    assert status == 1 and '3 SPARQL expression(s)' in said, said
    for shape in ('OneShape', 'TwoShape', 'ThreeShape'):
        assert f'of <{EX}{shape}>' in said, said


WITHOUT_EFFECT = {
    'constraint-off': f'ex:S a sh:NodeShape ; {NODE} ; {CONSTRAINT[:-1]}; sh:deactivated true ] .',
    'rule-off': f'ex:S a sh:NodeShape ; {NODE} ; {RULE[:-1]}; sh:deactivated true ] .',
    'shape-off': f'ex:S a sh:NodeShape ; {NODE} ; sh:deactivated true ; {CONSTRAINT} ; {RULE} .',
    'unreferenced': f'ex:S a sh:NodeShape ; {CONSTRAINT} ; {RULE} .',
    'referenced-by-unreferenced': f'ex:R a sh:NodeShape ; sh:node ex:S . ex:S a sh:NodeShape ; {CONSTRAINT} .',
    # as pySHACL: a rule is for the targets of its own shape
    'rule-reached': f'ex:R a sh:NodeShape ; {CLASS} ; sh:node ex:S . ex:S a sh:NodeShape ; {RULE} .',
    'class-that-targets-itself': f'ex:Machine {AN_OWL_CLASS} ; {CLASS} ; {CONSTRAINT} .',
}


@pytest.mark.parametrize('engine', ['classic', 'ladder'])
@pytest.mark.parametrize('case', list(WITHOUT_EFFECT))
def test_what_takes_no_effect_is_not_named(platform, capsys, case, engine):  # noqa: F811
    """Scenario "Without effect"."""
    status, said, output = compile_kms(platform[0], f'off-{engine}-{case}', WITHOUT_EFFECT[case] + '\n', engine, capsys)
    assert status == 0, said
    assert 'left out' not in said
    assert coverage(output)['queries']['all'] == (1 if case == 'class-that-targets-itself' else 0)


ALREADY_NAMED = {
    'rule-subjects-of': f'ex:S a sh:NodeShape ; sh:targetSubjectsOf ex:trust ; {RULE} .',
    'property-alone': f'ex:S a sh:NodeShape ; {CLASS} ; sh:property [ sh:path ex:speed ; {CONSTRAINT} ] .',
    'relationship': f'ex:S a sh:NodeShape ; {CONSTRAINT} . ex:O a sh:NodeShape ; {CLASS} ; '
                    'sh:property [ sh:path ex:hasPart ; sh:property [ sh:path ngsild:hasObject ; sh:node ex:S ] ] .',
    'two-targets': f'ex:S a sh:NodeShape ; sh:targetSubjectsOf ex:trust ; {NODE} ; {CONSTRAINT} .',
}


@pytest.mark.parametrize('case', list(ALREADY_NAMED))
def test_what_another_error_names_is_not_listed_twice(platform, capsys, case):  # noqa: F811
    status, said, _ = compile_kms(platform[0], f'named-{case}', ALREADY_NAMED[case] + '\n', 'classic', capsys)
    assert status == 1 and f'<{EX}S>' in said, said
    assert 'left out' not in said, said


def test_the_error_of_one_shape_does_not_hide_another(platform, capsys):  # noqa: F811
    shapes = ALREADY_NAMED['property-alone'] + f'\nex:T a sh:NodeShape ; {CLASS} ; ' \
        f'sh:property [ sh:path ex:speed ; {VALUE} ; {CONSTRAINT} ] .\n'
    status, said, _ = compile_kms(platform[0], 'hides-nothing', shapes, 'classic', capsys)
    assert status == 1 and f'of <{EX}T>' in said and said.count('would be left out') == 1, said


def test_two_errors_in_one_text_hide_nothing(platform, capsys):  # noqa: F811
    """The errors of two other constraints are one text, which names this shape and a target sh:targetSubjectsOf."""
    shapes = f'ex:A a sh:NodeShape ; {CLASS} ; {NODE} ; {CONSTRAINT} ; sh:property [ sh:path ex:limit ; ' \
        f'sh:property [ sh:path ex:unknown ] ] .\n{ALREADY_NAMED["rule-subjects-of"]}\n'
    status, said, _ = compile_kms(platform[0], 'one-text', shapes, 'classic', capsys)
    assert status == 1 and f'in node shape <{EX}A>' in said and 'the target sh:targetSubjectsOf and' in said, said
    assert f'of <{EX}A>' in said and 'sh:targetNode <urn:m:1>' in said, said


def test_a_constraint_shared_by_two_shapes():
    """It is compiled for one shape and left out for the other."""
    graph = rdflib.Graph().parse(data=semantics.SHAPES + f'ex:A a sh:NodeShape ; {CLASS} ; sh:sparql ex:C .\n'
                                 f'ex:B a sh:NodeShape ; {NODE} ; sh:sparql ex:C .\n'
                                 'ex:C sh:message "m" ; sh:select "SELECT $this WHERE { $this a ex:M }" .',
                                 format='turtle')
    assert [str(one.shape) for one in sparql_nodes.left_out(graph)] == [f'{EX}B']


@pytest.mark.parametrize('case', ['constraint-node', 'rule-sparql-target', 'no-message', 'triple-rule'])
def test_the_check_names_the_same_without_a_build(platform, capsys, case):  # noqa: F811
    """Scenario "Checked without a build"."""
    shapes, _ = CASES[case]
    _, built, _ = compile_kms(platform[0], f'check-{case}', shapes + '\n', 'classic', capsys)
    path = str(platform[0] / f'check-{case}' / 'shacl.ttl')
    assert check_queries.main([path]) == 1
    said = capsys.readouterr().out
    reason = next(line for line in built.splitlines() if 'problem :' in line)
    assert reason in said.splitlines() and f'of <{EX}LeftShape>' in said
    assert check_queries.main([path], as_json=True) == 1
    (found,) = json.loads(capsys.readouterr().out)
    assert found['shape'] == f'{EX}LeftShape' and found['reason'] in reason
    assert bool(found['line']) == bool(found['query'])


def test_nothing_of_the_repository_is_left_out():
    """No false alarm on the packages, fixtures and rule sets of the repository."""
    seen, left = 0, []
    for path in sorted(MODEL.rglob('*.ttl')):
        if {'node_modules', 'output', 'miniconda3'} & set(path.parts):
            continue
        text = path.read_text(errors='ignore')
        if 'sparql' not in text and 'sh:rule' not in text:
            continue
        graph = rdflib.Graph().parse(path)
        here = len(list(graph.subject_objects(SH.sparql))) + len(list(graph.subject_objects(SH.rule)))
        seen += here
        left += [(str(path.relative_to(MODEL)), str(one.shape), one.reason) for one in sparql_nodes.left_out(graph)]
    assert seen > 100, 'the test reads the files'
    assert left == []
