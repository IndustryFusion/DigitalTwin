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

"""A new package carries the complete NGSI-LD vocabulary (openspec gh-1418-init-local-vocabulary).

Run WITHOUT the SEMFORGE_NGSILD this directory's conftest sets: with it, every
unit test created packages with the repository's vocabulary, and none saw that
`semforge new` pinned the official one, which declares neither hasValue nor
observedAt (#1418).
"""

import filecmp
import os
import socket

import pytest
from click.testing import CliRunner

from semforge.cli import cli
from semforge.package import components as comp

HERE = os.path.dirname(os.path.abspath(__file__))
REPOSITORY_VOCABULARY = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'ontology', 'ngsild.ttl'))
SHIPPED = os.path.normpath(os.path.join(HERE, '..', '..', 'semforge', 'package', 'vocabularies', 'ngsild.ttl'))


@pytest.fixture
def user(monkeypatch, tmp_path):
    """As a user runs the SDK: no SEMFORGE_NGSILD, and no network."""
    monkeypatch.delenv('SEMFORGE_NGSILD', raising=False)

    def refused(*args, **kwargs):
        raise OSError('network access in a test of a new package')

    monkeypatch.setattr(socket.socket, 'connect', refused)
    monkeypatch.chdir(tmp_path)
    return CliRunner()


def test_the_shipped_copy_is_the_repositorys():
    assert os.path.isfile(SHIPPED), SHIPPED
    assert filecmp.cmp(SHIPPED, REPOSITORY_VOCABULARY, shallow=False), \
        f'{SHIPPED} differs from {REPOSITORY_VOCABULARY}: update the SDK copy with the repository file'


def test_a_new_package_carries_the_complete_vocabulary(user, tmp_path):
    result = user.invoke(cli, ['new', 'demo', '--namespace', 'https://example.org/demo/'])
    assert result.exit_code == 0, result.output
    copy = tmp_path / 'demo' / 'vocabulary' / 'ngsild.ttl'
    assert filecmp.cmp(copy, REPOSITORY_VOCABULARY, shallow=False)
    ngsild = comp._descriptor(str(tmp_path / 'demo'))['ngsild']
    source = ngsild.get('source') if isinstance(ngsild, dict) else ngsild
    assert source == 'vocabulary/ngsild.ttl'


def test_a_new_package_passes_check_offline(user):
    assert user.invoke(cli, ['new', 'demo', '--namespace', 'https://example.org/demo/']).exit_code == 0
    result = user.invoke(cli, ['check', 'demo'])
    assert result.exit_code == 0, result.output
    assert 'undeclared-path' not in result.output


def test_a_new_package_tests_without_ngsild_findings(user):
    assert user.invoke(cli, ['new', 'demo', '--namespace', 'https://example.org/demo/']).exit_code == 0
    result = user.invoke(cli, ['test', 'demo'])
    assert result.exit_code == 0, result.output
    assert 'declared by no NGSI-LD vocabulary' not in result.output


def test_init_does_the_same(user, tmp_path):
    os.makedirs('plant')
    result = user.invoke(cli, ['init', 'plant'])
    assert result.exit_code == 0, result.output
    assert (tmp_path / 'plant' / 'vocabulary' / 'ngsild.ttl').is_file()
    assert user.invoke(cli, ['verify', 'plant']).exit_code == 0


def test_semforge_ngsild_still_overrides(user, tmp_path, monkeypatch):
    other = tmp_path / 'other-ngsild.ttl'
    other.write_text(open(REPOSITORY_VOCABULARY, encoding='utf-8').read())
    monkeypatch.setenv('SEMFORGE_NGSILD', str(other))
    assert user.invoke(cli, ['new', 'demo', '--namespace', 'https://example.org/demo/']).exit_code == 0
    assert (tmp_path / 'demo' / 'vocabulary' / 'other-ngsild.ttl').is_file()
