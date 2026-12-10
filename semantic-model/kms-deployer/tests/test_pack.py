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

"""What `make flink-deploy` hands the Job: a package, or loose files as one."""

import json
import os

import pytest

from semforge.package.archive import verify

from kms_deployer import pack
from conftest import entity, write_package


def test_a_package_is_packed(tmp_path, capsys):
    root = write_package(str(tmp_path / 'p'), [entity('urn:a')], name='p')

    assert pack.main([root, str(tmp_path / 'out.kms.zip')]) == 0

    verified = verify(str(tmp_path / 'out.kms.zip'))
    assert verified.ok and verified.name == 'p'
    assert verified.digest in capsys.readouterr().out


def test_loose_files_become_an_adhoc_package(tmp_path):
    """Scenario: The e2e files (the packing side)."""
    src = write_package(str(tmp_path / 'loose'), [entity('urn:a')])
    os.unlink(os.path.join(src, 'kms.yaml'))
    out = str(tmp_path / 'adhoc.kms.zip')

    code = pack.main(['--shacl', os.path.join(src, 'shacl.ttl'),
                      '--knowledge', os.path.join(src, 'knowledge.ttl'),
                      '--model', os.path.join(src, 'model-instance.jsonld'), out])

    assert code == 0
    tree = str(tmp_path / 'tree')
    verified = verify(out, into=tree)
    assert verified.ok and verified.name == 'adhoc' and verified.version == '0.0.0'
    with open(os.path.join(tree, 'shacl.ttl')) as a, open(os.path.join(src, 'shacl.ttl')) as b:
        assert a.read() == b.read()
    with open(os.path.join(tree, 'model-instance.jsonld')) as handle:
        assert json.load(handle)[0]['id'] == 'urn:a'


def test_an_invalid_package_is_refused(tmp_path, capsys):
    root = write_package(str(tmp_path / 'p'), [entity('urn:a')])
    os.unlink(os.path.join(root, 'shacl.ttl'))

    assert pack.main([root, str(tmp_path / 'x.kms.zip')]) == 2
    assert 'shacl' in capsys.readouterr().err
    assert not os.path.exists(tmp_path / 'x.kms.zip')


def test_loose_files_need_all_three(tmp_path):
    with pytest.raises(SystemExit):
        pack.main(['--shacl', 'a.ttl', str(tmp_path / 'x.kms.zip')])
