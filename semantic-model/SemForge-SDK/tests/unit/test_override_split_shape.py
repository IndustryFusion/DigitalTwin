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

"""An override finds its constraint in any statement of the shape (#1441).

Turtle lets one file say more about a shape in a second statement. An override
read only one statement per shape, so a constraint in the other matched nothing.
"""

import os

import rdflib
from click.testing import CliRunner

from semforge.cli import cli
from semforge.package import components as comp

SPLIT = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix ex: <https://example.org/demo/> .

ex:MachineShape a sh:NodeShape ;
    sh:targetClass ex:Machine ;
    sh:property [ sh:path ex:hasTemperature ;
            sh:maxCount 1 ;
            sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 120.0 ] ] .

ex:OtherShape a sh:NodeShape ;
    sh:targetClass ex:Other .

ex:MachineShape sh:property [ sh:path ex:hasPressure ;
        sh:maxCount 1 ;
        sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 10.0 ] ] .
"""


def override(path, constraint='sh:maxCount', value=2, **more):
    return comp.Override(shape='ex:MachineShape', path=path, constraint=constraint, value=value, **more)


def graph(text):
    return rdflib.Graph().parse(data=text, format='turtle')


def max_count(text, attribute):
    g = graph(text)
    sh = rdflib.Namespace('http://www.w3.org/ns/shacl#')
    for prop in g.objects(None, sh.property):
        if (prop, sh.path, rdflib.URIRef('https://example.org/demo/' + attribute)) in g:
            value = g.value(prop, sh.maxCount)
            return None if value is None else value.toPython()
    return None


def test_a_constraint_in_the_first_statement_is_found():
    text, results = comp.apply_to_text(SPLIT, [override('ex:hasTemperature')])
    assert results == [(1, ['1'])]
    assert max_count(text, 'hasTemperature') == 2
    assert max_count(text, 'hasPressure') == 1


def test_a_constraint_in_the_second_statement_is_found():
    text, results = comp.apply_to_text(SPLIT, [override('ex:hasPressure')])
    assert results == [(1, ['1'])]
    assert max_count(text, 'hasPressure') == 2
    assert max_count(text, 'hasTemperature') == 1


def test_both_in_one_run():
    text, results = comp.apply_to_text(SPLIT, [override('ex:hasTemperature'), override('ex:hasPressure', value=3)])
    assert results == [(1, ['1']), (1, ['1'])]
    assert (max_count(text, 'hasTemperature'), max_count(text, 'hasPressure')) == (2, 3)
    graph(text)


def test_a_value_constraint_in_the_first_statement():
    text, results = comp.apply_to_text(
        SPLIT, [override(['ex:hasTemperature', 'ngsild:hasValue'], 'sh:maxInclusive', 100)])
    assert results == [(1, ['120.0'])]
    assert 'sh:maxInclusive 100.0' in text and 'sh:maxInclusive 10.0' in text


def test_removing_a_constraint_in_the_first_statement():
    text, results = comp.apply_to_text(SPLIT, [override('ex:hasTemperature', remove=True)])
    assert results == [(1, ['1'])]
    assert max_count(text, 'hasTemperature') is None


def test_deactivating_the_shape_is_written_once():
    text, results = comp.apply_to_text(SPLIT, [comp.Override(shape='ex:MachineShape', deactivate=True)])
    assert results == [(1, [])]
    g = graph(text)
    deactivated = list(g.objects(rdflib.URIRef('https://example.org/demo/MachineShape'),
                                 rdflib.URIRef('http://www.w3.org/ns/shacl#deactivated')))
    assert len(deactivated) == 1
    assert text.count('deactivated') == 1


def test_the_same_path_in_both_statements():
    """Both constraints are changed, and both old values reported in the order of the file."""
    twice = SPLIT + """
ex:MachineShape sh:property [ sh:path ex:hasTemperature ; sh:maxCount 5 ] .
"""
    text, results = comp.apply_to_text(twice, [override('ex:hasTemperature')])
    assert results == [(2, ['1', '5'])]
    sh = rdflib.Namespace('http://www.w3.org/ns/shacl#')
    g = graph(text)
    counts = [g.value(prop, sh.maxCount).toPython()
              for prop in g.subjects(sh.path, rdflib.URIRef('https://example.org/demo/hasTemperature'))]
    assert counts == [2, 2]


def test_a_copy_made_by_the_older_version_is_not_reused(tmp_path, monkeypatch):
    """The component's copy with the overrides applied is kept between runs. One made before
    overrides read every statement holds the component's old value, and must be made again."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    def run(*arguments):
        result = runner.invoke(cli, list(arguments))
        assert result.exit_code == 0, result.output

    run('new', 'demo', '--namespace', 'https://example.org/demo/')
    shapes = tmp_path / 'demo' / 'shacl.ttl'
    shapes.write_text(shapes.read_text() + """
demoShacl:MachineShape sh:property [ sh:path demoEntities:hasTemperature ;
        sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 110.0 ] ] .
""")
    run('pack', 'demo', '-o', 'demo.kms.zip')
    run('new', 'line', '--namespace', 'https://example.org/line/')
    run('component', 'add', 'demo.kms.zip', '--to', 'line')
    root = str(tmp_path / 'line')
    wanted = [comp.Override(shape='demoShacl:MachineShape', path='demoEntities:hasState',
                            constraint='sh:maxCount', value=2)]

    # As version 2 made it: the constraint in the first statement is not found.
    with monkeypatch.context() as older:
        older.setattr(comp, 'EFFECTIVE_VERSION', 2)
        older.setattr(comp, 'apply_to_text', lambda text, overrides, prefixes=None: (text, [(0, [])]))
        stale = comp.resolve(root)
        assert comp.effective(root, stale, wanted)[0].matched == 0
        assert os.path.isfile(os.path.join(stale[0].root, '.overrides.json'))

    fresh = comp.resolve(root)
    assert comp.effective(root, fresh, wanted)[0].matched == 1
    assert fresh[0].root != stale[0].root
