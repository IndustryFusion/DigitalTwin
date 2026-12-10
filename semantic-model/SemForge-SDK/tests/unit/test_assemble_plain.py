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

"""`semforge assemble` of a plain package (openspec gh-1328-kms-deployer).

Whatever layout contracts/kms-package allows, the assembled package has the
ONE layout shacl2flink reads: shapes and knowledge under shacl/ and
knowledge/, the model in model-instance.jsonld at the root. The SDK resolves
the roles; nothing downstream knows where a package may keep them. A plain
package is only relaid out: its entities are not changed.
"""

import json
import os
import shutil

import pytest
from click.testing import CliRunner

from semforge.cli import cli
from semforge.package import components as comp
from semforge.package.assemble import assemble
from semforge.package.conformance import check

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'kms', 'example'))


def _example(target):
    shutil.copytree(EXAMPLE, target, ignore=shutil.ignore_patterns('.kms', '.semforge'))
    return target


def _entities(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def _model(out):
    return _entities(os.path.join(out, 'model-instance.jsonld'))


@pytest.fixture
def plain(tmp_path):
    return _example(str(tmp_path / 'plain'))


def test_the_root_layout_assembles_unchanged(plain, tmp_path):
    out = str(tmp_path / 'flat')
    result = assemble(plain, out)
    assert result.sources == [] and result.overrides == []
    assert _model(out) == _entities(os.path.join(plain, 'model-instance.jsonld'))
    report = check(out)
    assert report.ok, report.problems
    assert report.roles['shacl'] == ['shacl/example--shacl.ttl']
    assert report.roles['knowledge'] == ['knowledge/example--knowledge.ttl']
    assert report.roles['model-instance'] == ['model-instance.jsonld']
    assembled_from = comp._descriptor(out)['assembledFrom']
    assert assembled_from['components'] == []
    assert assembled_from['package']['digest'] == check(plain).digest


def test_a_model_grouped_under_model(plain, tmp_path):
    """The layout of the package that failed the deployer's build."""
    os.makedirs(os.path.join(plain, 'model'))
    shutil.move(os.path.join(plain, 'model-instance.jsonld'),
                os.path.join(plain, 'model', 'model-instance.jsonld'))
    shutil.move(os.path.join(plain, 'examples'), os.path.join(plain, 'model', 'examples'))
    out = str(tmp_path / 'flat')
    assemble(plain, out)
    assert _model(out) == _entities(os.path.join(plain, 'model', 'model-instance.jsonld'))
    assert not os.path.exists(os.path.join(out, 'model'))
    assert check(out).ok


@pytest.mark.parametrize('where', ['model-instance', os.path.join('model', 'model-instance')])
def test_a_model_directory_is_one_model(plain, tmp_path, where):
    """Its own documents only, not its subdirectories; a @graph's context goes
    to each of its entities."""
    entities = _entities(os.path.join(plain, 'model-instance.jsonld'))
    os.remove(os.path.join(plain, 'model-instance.jsonld'))
    folder = os.path.join(plain, where)
    os.makedirs(os.path.join(folder, 'drafts'))
    first, rest = entities[0], entities[1:]
    context = first.pop('@context')
    with open(os.path.join(folder, 'a.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump({'@context': context, '@graph': [first]}, handle)
    with open(os.path.join(folder, 'b.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump(rest, handle)
    with open(os.path.join(folder, 'drafts', 'c.jsonld'), 'w', encoding='utf-8') as handle:
        json.dump([{'id': 'urn:draft:1', 'type': 'T'}], handle)
    out = str(tmp_path / 'flat')
    assemble(plain, out)
    model = _model(out)
    assert model == [dict(first, **{'@context': context})] + rest
    assert 'urn:draft:1' not in {e['id'] for e in model}
    assert check(out).ok


def test_knowledge_and_shapes_as_directories(plain, tmp_path):
    for role in ('knowledge', 'shacl'):
        os.makedirs(os.path.join(plain, role))
        shutil.move(os.path.join(plain, f'{role}.ttl'), os.path.join(plain, role, 'main.ttl'))
    out = str(tmp_path / 'flat')
    assemble(plain, out)
    report = check(out)
    assert report.ok, report.problems
    assert report.roles['knowledge'] == ['knowledge/example--main.ttl']
    assert report.roles['shacl'] == ['shacl/example--main.ttl']


def test_a_plain_package_keeps_its_entities_contexts(plain, tmp_path):
    """Inlining the context is for components; a plain package is relaid out."""
    out = str(tmp_path / 'flat')
    assemble(plain, out, inline_context=True)
    assert _model(out) == _entities(os.path.join(plain, 'model-instance.jsonld'))
    assert comp._descriptor(out)['assembledFrom']['context'] == 'published'


def test_the_command_assembles_a_plain_package(plain, tmp_path):
    out = CliRunner().invoke(cli, ['assemble', plain, '-o', str(tmp_path / 'flat'),
                                   '--default-context', 'inline'])
    assert out.exit_code == 0, out.output
    assert 'assembled example' in out.output
