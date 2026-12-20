#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""sh:class on the elements of a list attribute is not checked (#1453); the build says so,
once per node shape and attribute, instead of passing the shape silently (#1210)."""

import os
import shutil
import subprocess
import sys

import rdflib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import lib.list_elements as list_elements  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'create_sql_checks_from_shacl.py')
TEST34 = os.path.join(HERE, 'sql-tests', 'kms-constraints', 'test34')
GENERATED = os.path.join(HERE, '..', '..', 'opcua', 'tests', 'owl2instances', 'test_enum_array_default.NodeSet2.shacl')

PREFIXES = '''
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ngsi-ld: <https://uri.etsi.org/ngsi-ld/> .
@prefix ex: <https://example.org/> .
'''
MEMBER = '( [ sh:zeroOrMorePath rdf:rest ] rdf:first )'


def graph(text):
    """the shapes in text, with MEMBER for the path of a list's member"""
    g = rdflib.Graph()
    g.parse(data=PREFIXES + text.replace('MEMBER', MEMBER), format='turtle')
    return g


def test_a_class_on_the_elements_of_a_list_is_named_with_its_shape_attribute_and_class():
    g = graph('''ex:MachineShape a sh:NodeShape ; sh:targetClass ex:Machine ;
        sh:property [ sh:path ex:hasModes ;
            sh:property [ sh:path ngsi-ld:hasValueList ;
                sh:property [ sh:path MEMBER ; sh:class ex:Mode ] ] ] .''')
    assert list_elements.warnings(g) == [
        'WARNING: sh:class on the elements of a list attribute is not checked, see #1453: '
        'shape https://example.org/MachineShape, attribute https://example.org/hasModes '
        '(class https://example.org/Mode)']


def test_the_generated_form_inside_sh_or_is_found_and_two_classes_of_an_attribute_make_one_line():
    # as the OPC UA generator writes it: a list of the class or the empty list, in sh:or
    g = graph('''ex:MachineShape a sh:NodeShape ;
        sh:property [ sh:path ex:hasModes ;
            sh:or ( [ sh:property [ sh:path ngsi-ld:hasValue ; sh:class ex:Mode ] ]
                    [ sh:property [ sh:path ngsi-ld:hasValueList ;
                        sh:or ( [ sh:property [ sh:path MEMBER ; sh:class ex:Mode, ex:OtherMode ] ]
                                [ sh:hasValue () ] ) ] ] ) ] .''')
    assert list_elements.unchecked(g) == [
        ('shape https://example.org/MachineShape', 'https://example.org/hasModes',
         ['https://example.org/Mode', 'https://example.org/OtherMode'])]


def test_what_the_validation_checks_draws_no_warning():
    g = graph('''ex:MachineShape a sh:NodeShape ;
        sh:property [ sh:path ex:hasState ;
            sh:property [ sh:path ngsi-ld:hasValue ; sh:class ex:State ] ] ;
        sh:property [ sh:path ex:hasLevels ;
            sh:property [ sh:path ngsi-ld:hasValueList ;
                sh:property [ sh:path MEMBER ; sh:datatype xsd:integer ] ] ] .''')
    assert list_elements.warnings(g) == []


def test_an_unnamed_shape_is_named_by_its_targets_the_same_in_every_run():
    g = graph('''[] a sh:NodeShape ; sh:targetClass ex:Machine ;
        sh:property [ sh:path ex:hasModes ;
            sh:property [ sh:path ngsi-ld:hasValueList ;
                sh:property [ sh:path MEMBER ; sh:class ex:Mode ] ] ] .''')
    assert list_elements.unchecked(g)[0][0] == 'an unnamed shape with sh:targetClass https://example.org/Machine'


def test_a_shape_the_opc_ua_generator_wrote_draws_one_warning_per_attribute():
    g = rdflib.Graph()
    g.parse(GENERATED, format='turtle')
    found = {(shape, attribute) for shape, attribute, _ in list_elements.unchecked(g)}
    assert found == {('shape http://my.test/shacl/AlphaTypeShape', 'http://my.test/' + name)
                     for name in ('hasMode', 'hasModeValue', 'hasRule', 'hasRules')}


def test_the_build_prints_the_warnings_on_stderr_and_still_compiles(tmp_path):
    for name in ('context.jsonld', 'shacl.ttl', 'knowledge.ttl'):
        shutil.copy(os.path.join(TEST34, name), tmp_path / name)
    result = subprocess.run([sys.executable, SCRIPT, '-c', 'context.jsonld', 'shacl.ttl', 'knowledge.ttl'],
                            cwd=tmp_path, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = [line for line in result.stderr.splitlines() if list_elements.MESSAGE in line]
    assert len(lines) == 3
    assert any('attribute https://example.org/subclass/hasEvents' in line for line in lines)
    assert list_elements.MESSAGE not in result.stdout
    assert (tmp_path / 'output').is_dir()
