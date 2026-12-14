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
"""The check of `make test-compaction` fails when the forms differ (openspec gh-1153-kms-compaction)."""

import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('compaction_compare', os.path.join(HERE, 'compaction', 'compare.py'))
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)

TYPE = repr('<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>')
SUB = repr('<http://www.w3.org/2000/01/rdf-schema#subClassOf>')
PART = repr('<http://example.org/partOf>')
LABEL = repr('<http://www.w3.org/2000/01/rdf-schema#label>')
TRANSITIVE = repr('<http://www.w3.org/2002/07/owl#TransitiveProperty>')


def row(s, p, o):
    return (repr(s), p, repr(o), 0)


FULL = [row('<a>', TYPE, '<C>'), row('<C>', SUB, '<D>'), row('<C>', SUB, '<C>'), row('<a>', LABEL, '"A"'),
        (repr('<http://example.org/partOf>'), TYPE, TRANSITIVE, 0), row('<x>', PART, '<y>'), row('<y>', PART, '<z>'),
        row('<x>', PART, '<z>')]


def test_the_same_closure_and_fewer_other_rows_pass():
    compacted = [r for r in FULL if r[1] != LABEL]
    compare.compare_rdf(FULL, compacted)


def test_a_missing_subclass_row_fails():
    with pytest.raises(compare.Differs, match='subClassOf'):
        compare.compare_rdf(FULL, [r for r in FULL if r != row('<C>', SUB, '<D>')])


def test_a_missing_type_row_fails():
    with pytest.raises(compare.Differs, match='type'):
        compare.compare_rdf(FULL, [r for r in FULL if r != row('<a>', TYPE, '<C>')])


def test_a_missing_row_of_a_transitive_property_fails():
    with pytest.raises(compare.Differs, match='partOf'):
        compare.compare_rdf(FULL, [r for r in FULL if r != row('<x>', PART, '<z>')])


def test_a_row_the_source_lacks_fails():
    with pytest.raises(compare.Differs, match='rows the source does not'):
        compare.compare_rdf(FULL, FULL + [row('<b>', LABEL, '"B"')])


def test_blank_node_labels_do_not_count(tmp_path):
    for name, label in (('one', '_:abc'), ('two', '_:xyz')):
        out = tmp_path / name
        out.mkdir()
        (out / 'rdf.sqlite').write_text(
            'CREATE TABLE `rdf` (`subject` STRING, `predicate` STRING, `object` STRING, `index` INTEGER);\n'
            f"INSERT INTO `rdf` VALUES ('{label}', '<p>', '<o>', 0);\n")
    assert compare.rdf_rows(str(tmp_path / 'one')) == compare.rdf_rows(str(tmp_path / 'two'))


def test_output_files_must_be_identical(tmp_path):
    full, compacted = tmp_path / 'full', tmp_path / 'compacted'
    for out in (full, compacted):
        out.mkdir()
        (out / 'rdf.sqlite').write_text(str(out))
        (out / 'shacl-validation.sqlite').write_text('SELECT 1;')
    assert compare.compare_outputs(str(full), str(compacted)) == 1
    (compacted / 'shacl-validation.sqlite').write_text('SELECT 2;')
    with pytest.raises(compare.Differs, match='shacl-validation.sqlite differs'):
        compare.compare_outputs(str(full), str(compacted))


def test_an_output_file_of_one_form_only_fails(tmp_path):
    full, compacted = tmp_path / 'full', tmp_path / 'compacted'
    full.mkdir()
    compacted.mkdir()
    (full / 'ngsild.sqlite').write_text('x')
    with pytest.raises(compare.Differs, match='for one form only'):
        compare.compare_outputs(str(full), str(compacted))


def test_a_directory_without_descriptor_is_wrapped(tmp_path):
    source = tmp_path / 'e2e-kms'
    source.mkdir()
    for name in ('knowledge.ttl', 'shacl.ttl', 'model-instance.jsonld'):
        (source / name).write_text('')
    package = compare.as_package(str(source), str(tmp_path / 'work'))
    assert (open(os.path.join(package, 'kms.yaml')).read() ==
            'name: e2e-kms\nversion: 0.0.0\nformat: 1\n')
    assert compare.as_package(package, str(tmp_path / 'again')) == package


def test_models_are_the_main_model_and_the_suite(tmp_path):
    (tmp_path / 'model-instance.jsonld').write_text('[]')
    (tmp_path / 'examples' / 'test_X' / 'bad').mkdir(parents=True)
    (tmp_path / 'examples' / 'test_X' / 'bad' / 'one.jsonld').write_text('[]')
    (tmp_path / 'examples' / 'README.md').write_text('')
    assert compare.models(str(tmp_path)) == ['examples/test_X/bad/one.jsonld', 'model-instance.jsonld']
