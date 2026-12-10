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

"""The prepared build (openspec gh-1328-kms-deployer, design 15): packed,
stored with the package's server, recorded by the deployer alone."""

import io
import json
import os
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import FakeConfigMaps
from kms_deployer import prepared

DIGEST = 'sha256:' + 'a' * 64


class Store:
    """The package server's side: PUT keeps the body with its build key, GET
    gives it back; anything else from the routes."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.kept = {}
        self.seen = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, status, headers, body):
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PUT(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                outer.seen.append(('PUT', self.path, dict(self.headers)))
                if self.path in outer.routes:
                    return self._answer(*outer.routes[self.path])
                outer.kept[self.path] = (self.headers.get('X-KMS-Build-Key'), body)
                self._answer(204, {}, b'')

            def do_GET(self):
                outer.seen.append(('GET', self.path, dict(self.headers)))
                if self.path in outer.routes:
                    return self._answer(*outer.routes[self.path])
                if self.path not in outer.kept:
                    return self._answer(404, {}, b'')
                key, body = outer.kept[self.path]
                self._answer(200, {'X-KMS-Build-Key': key, 'Content-Type': 'application/gzip'}, body)
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'


@pytest.fixture
def token_file(tmp_path):
    path = tmp_path / 'token'
    path.write_text('PROJECTED-TOKEN\n')
    return str(path)


@pytest.fixture
def build_dir(tmp_path):
    root = tmp_path / 'prepared'
    (root / 'output').mkdir(parents=True)
    (root / 'output' / 'rdf.postgres').write_text('INSERT 1;\n')
    (root / 'chart' / 'templates').mkdir(parents=True)
    (root / 'chart' / 'Chart.yaml').write_text('name: shacl\n')
    (root / 'merged').mkdir()
    (root / 'merged' / 'shacl.ttl').write_text('<a> <b> <c> .\n')
    return str(root)


def test_a_packed_build_unpacks_as_it_was(build_dir, tmp_path):
    sha, size = prepared.pack(build_dir, str(tmp_path / 'p.tgz'))
    assert size == os.path.getsize(tmp_path / 'p.tgz')
    assert sha == prepared.sha256(str(tmp_path / 'p.tgz'))
    into = tmp_path / 'back'
    prepared.unpack(str(tmp_path / 'p.tgz'), str(into))
    assert (into / 'output' / 'rdf.postgres').read_text() == 'INSERT 1;\n'
    assert (into / 'chart' / 'Chart.yaml').read_text() == 'name: shacl\n'


def _archive(tmp_path, add):
    path = tmp_path / 'bad.tgz'
    with tarfile.open(path, 'w:gz') as tar:
        add(tar)
    return str(path)


def _file(tar, name, data=b'x'):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


@pytest.mark.parametrize('add', [
    lambda tar: _file(tar, '/etc/evil'),
    lambda tar: _file(tar, '../evil'),
    lambda tar: _file(tar, 'output/../../evil'),
    lambda tar: tar.addfile(_link('link', '/etc/passwd')),
    lambda tar: tar.addfile(_link('hard', 'output/x', tarfile.LNKTYPE)),
    lambda tar: tar.addfile(_device('dev')),
], ids=['absolute', 'parent', 'parent inside', 'symlink', 'hard link', 'device'])
def test_an_archive_that_leaves_its_directory_is_refused(tmp_path, add):
    with pytest.raises(prepared.NotUsable, match='refused'):
        prepared.unpack(_archive(tmp_path, add), str(tmp_path / 'into'))
    assert not (tmp_path / 'evil').exists()


def _link(name, target, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


def _device(name):
    info = tarfile.TarInfo(name)
    info.type = tarfile.CHRTYPE
    return info


def test_the_entry_and_the_current_build_key(build_dir):
    maps = FakeConfigMaps()
    prepared.record_build(maps, 'sha256:key1')
    prepared.record(maps, DIGEST, {'build': 'sha256:key1', 'sha256': 'f' * 64, 'size': 3,
                                   'at': '2026-12-08T20:00:00Z', 'job': 'j', 'name': 'p', 'version': '1'})
    data = maps.get(prepared.CONFIGMAP)['data']
    assert data['build'] == 'sha256:key1'
    assert json.loads(data['a' * 64])['sha256'] == 'f' * 64
    assert prepared.entry(maps, DIGEST)['name'] == 'p'
    assert prepared.entry(maps, 'sha256:' + 'b' * 64) is None
    assert prepared.current_build(maps) == 'sha256:key1'


def test_the_latest_fifty_are_kept(build_dir):
    maps = FakeConfigMaps()
    prepared.record_build(maps, 'k')
    for i in range(prepared.KEEP + 5):
        prepared.record(maps, f'sha256:{i:064x}', {'build': 'k', 'at': f'2026-12-08T20:{i // 60:02d}:{i % 60:02d}Z'})
    data = maps.get(prepared.CONFIGMAP)['data']
    assert data['build'] == 'k'
    entries = [k for k in data if k != 'build']
    assert len(entries) == prepared.KEEP
    assert f'{0:064x}' not in entries and f'{prepared.KEEP + 4:064x}' in entries


def test_an_unreadable_entry_is_none():
    maps = FakeConfigMaps()
    maps.put(prepared.CONFIGMAP, {'a' * 64: 'not json'})
    assert prepared.entry(maps, DIGEST) is None


def test_upload_and_download(build_dir, tmp_path, token_file):
    store = Store()
    sha, size = prepared.pack(build_dir, str(tmp_path / 'p.tgz'))
    url = store.base + '/internal/kms/packages/x/prepared'
    prepared.upload(url, str(tmp_path / 'p.tgz'), 'sha256:key1', token_file=token_file, check=False)
    method, _, headers = store.seen[-1]
    assert method == 'PUT' and headers['Authorization'] == 'Bearer PROJECTED-TOKEN'
    assert headers['X-KMS-Build-Key'] == 'sha256:key1' and headers['Content-Type'] == 'application/gzip'
    key = prepared.download(url, str(tmp_path / 'back.tgz'), token_file=token_file, check=False)
    assert key == 'sha256:key1'
    assert prepared.sha256(str(tmp_path / 'back.tgz')) == sha


@pytest.mark.parametrize('status', [413, 404, 500])
def test_a_refused_upload(build_dir, tmp_path, token_file, status):
    store = Store({'/p': (status, {}, b'')})
    prepared.pack(build_dir, str(tmp_path / 'p.tgz'))
    with pytest.raises(prepared.PrepareFailed, match=str(status)):
        prepared.upload(store.base + '/p', str(tmp_path / 'p.tgz'), 'k', token_file=token_file, check=False)


def test_nothing_stored(tmp_path, token_file):
    store = Store()
    with pytest.raises(prepared.NotUsable, match='none is stored'):
        prepared.download(store.base + '/p', str(tmp_path / 'x'), token_file=token_file, check=False)


def test_a_redirect_is_not_followed(tmp_path, token_file):
    store = Store({'/p': (302, {'Location': 'http://elsewhere/'}, b'')})
    with pytest.raises(prepared.NotUsable, match='redirect'):
        prepared.download(store.base + '/p', str(tmp_path / 'x'), token_file=token_file, check=False)


def test_too_large(tmp_path, token_file):
    store = Store({'/p': (200, {'X-KMS-Build-Key': 'k'}, b'x' * 2048)})
    with pytest.raises(prepared.NotUsable, match='more than 1024'):
        prepared.download(store.base + '/p', str(tmp_path / 'x'), token_file=token_file,
                          check=False, limit=1024)


def test_urls_outside_the_cluster_are_refused(tmp_path, token_file):
    with pytest.raises(prepared.NotUsable):
        prepared.download('http://example.org/p', str(tmp_path / 'x'), token_file=token_file)
    with pytest.raises(prepared.PrepareFailed):
        prepared.upload('http://10.0.0.1/p', str(tmp_path / 'x'), 'k', token_file=token_file)
