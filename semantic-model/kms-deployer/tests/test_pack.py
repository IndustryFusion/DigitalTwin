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


def _bytes(path):
    with open(path, 'rb') as handle:
        return handle.read()


def test_the_same_content_packs_to_the_same_bytes(tmp_path, capsys):
    """Scenario: Packed twice (gh-1328: the same content, the same digest)."""
    root = write_package(str(tmp_path / 'p'), [entity('urn:a')], name='p')
    assert pack.main([root, str(tmp_path / 'a.kms.zip')]) == 0

    # The same content elsewhere, with other times, modes and creation order.
    other = str(tmp_path / 'elsewhere' / 'p')
    os.makedirs(other)
    for name in sorted(os.listdir(root), reverse=True):
        with open(os.path.join(root, name), 'rb') as src, open(os.path.join(other, name), 'wb') as dst:
            dst.write(src.read())
        os.chmod(os.path.join(other, name), 0o600)
        os.utime(os.path.join(other, name), (1_800_000_000, 1_800_000_000))
    assert pack.main([other, str(tmp_path / 'b.kms.zip')]) == 0

    assert _bytes(tmp_path / 'a.kms.zip') == _bytes(tmp_path / 'b.kms.zip')
    first, second = [line.split()[1] for line in capsys.readouterr().out.splitlines()]
    assert first == second


def test_loose_files_pack_to_the_same_bytes(tmp_path):
    src = write_package(str(tmp_path / 'loose'), [entity('urn:a')])
    files = ['--shacl', os.path.join(src, 'shacl.ttl'), '--knowledge', os.path.join(src, 'knowledge.ttl'),
             '--model', os.path.join(src, 'model-instance.jsonld')]

    assert pack.main(files + [str(tmp_path / 'a.kms.zip')]) == 0
    os.utime(os.path.join(src, 'shacl.ttl'), (1_800_000_000, 1_800_000_000))
    assert pack.main(files + [str(tmp_path / 'b.kms.zip')]) == 0

    assert _bytes(tmp_path / 'a.kms.zip') == _bytes(tmp_path / 'b.kms.zip')


def _unpacked(tmp_path):
    """A package as `semforge unpack` leaves it: its members and SHA256SUMS."""
    root = write_package(str(tmp_path / 'src'), [entity('urn:a')], name='p', version='0.1.1')
    assert pack.main([root, str(tmp_path / 'p.kms.zip')]) == 0
    tree = str(tmp_path / 'unpacked')
    verify(str(tmp_path / 'p.kms.zip'), into=tree)
    with open(os.path.join(tree, 'SHA256SUMS'), 'w') as handle:
        handle.write(_sums(tmp_path / 'p.kms.zip'))
    return tree


def _sums(archive):
    import zipfile
    with zipfile.ZipFile(archive) as handle:
        return handle.read('SHA256SUMS').decode()


def test_an_unpacked_package_unchanged_packs_without_a_word(tmp_path, capsys):
    tree = _unpacked(tmp_path)
    capsys.readouterr()

    assert pack.main([tree, str(tmp_path / 'again.kms.zip')]) == 0

    assert _bytes(tmp_path / 'again.kms.zip') == _bytes(tmp_path / 'p.kms.zip')
    assert 'changed' not in capsys.readouterr().err


def test_an_unpacked_package_changed_since_is_named(tmp_path, capsys):
    """Scenario: Changed since it was packed."""
    tree = _unpacked(tmp_path)
    before = pack.digest_of_sums(os.path.join(tree, 'SHA256SUMS'))
    with open(os.path.join(tree, 'shacl.ttl'), 'a') as handle:
        handle.write('# edited\n')
    capsys.readouterr()

    assert pack.main([tree, str(tmp_path / 'edited.kms.zip')]) == 0

    out, err = capsys.readouterr()
    after = out.split()[1]
    assert after != before
    assert 'p 0.1.1 was packed as ' + before in err and after in err
    assert 'shacl.ttl' in err
