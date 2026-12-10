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

"""contracts/kms-deployer: how the package gets in, and its verification."""

import os
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from semforge.package.archive import pack

from kms_deployer import source
from kms_deployer.source import Invalid, Rejected
from conftest import entity, write_package


@pytest.mark.parametrize('url', [
    'http://xana-backend/packages/1',
    'http://xana-backend:8080/packages/1',
    'https://xana-backend.iff.svc/p',
    'http://xana-backend.iff.svc.cluster.local:3000/p?token=1',
])
def test_in_cluster_urls(url):
    source.check_url(url)


@pytest.mark.parametrize('url', [
    'http://example.org/p', 'https://packages.example.com/x.kms.zip',
    'http://10.0.0.5/p', 'http://[::1]/p', 'http://127.0.0.1:8080/p',
    'ftp://xana-backend/p', 'http://user:pw@xana-backend/p', 'xana-backend/p',
    'http://evil.svc.example.org/p', 'http:///p',
])
def test_urls_outside_the_cluster(url):
    """Scenario: A URL outside the cluster."""
    with pytest.raises(Invalid):
        source.check_url(url)


@pytest.fixture
def archive(tmp_path):
    root = write_package(str(tmp_path / 'p'), [entity('urn:a')], name='p')
    return pack(root, str(tmp_path / 'p-1.0.0.kms.zip'))


class Server:
    def __init__(self, routes):
        self.routes = routes
        self.seen = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                outer.seen.append((self.path, self.headers.get('Authorization')))
                status, headers, body = outer.routes.get(self.path, (404, {}, b''))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'


@pytest.fixture
def token_file(tmp_path):
    path = tmp_path / 'token'
    path.write_text('PROJECTED-TOKEN\n')
    return str(path)


def fetch(server, path, digest, tmp_path, token_file):
    # check_url is bypassed for the loopback test server; it is tested above.
    return source.fetch(server.base + path, digest, str(tmp_path / 'in.kms.zip'),
                        token_file=token_file, check=False)


def test_fetch_sends_the_token_and_checks_the_digest(archive, tmp_path, token_file):
    """Scenario: The token the server sees (unit level)."""
    with open(archive.path, 'rb') as handle:
        server = Server({'/p': (200, {}, handle.read())})

    path = fetch(server, '/p', archive.digest, tmp_path, token_file)

    assert server.seen == [('/p', 'Bearer PROJECTED-TOKEN')]
    verified = source.verify(path, archive.digest, str(tmp_path / 'tree'))
    assert verified.name == 'p' and verified.digest == archive.digest
    assert os.path.isfile(os.path.join(verified.tree, 'kms.yaml'))


def test_another_digest(archive, tmp_path, token_file):
    """Scenario: Another digest."""
    with open(archive.path, 'rb') as handle:
        server = Server({'/p': (200, {}, handle.read())})
    path = fetch(server, '/p', 'sha256:' + '0' * 64, tmp_path, token_file)

    with pytest.raises(Rejected) as raised:
        source.verify(path, 'sha256:' + '0' * 64, str(tmp_path / 'tree'))
    assert 'digest' in str(raised.value)
    assert not os.path.exists(tmp_path / 'tree')


def test_a_redirect_is_not_followed(tmp_path, token_file):
    """Scenario: A redirect."""
    server = Server({'/p': (302, {'Location': '/q'}, b''), '/q': (200, {}, b'x')})

    with pytest.raises(Rejected) as raised:
        fetch(server, '/p', 'sha256:' + '0' * 64, tmp_path, token_file)
    assert 'redirect' in str(raised.value)
    assert [s[0] for s in server.seen] == ['/p']


def test_a_refused_download(tmp_path, token_file):
    server = Server({})

    with pytest.raises(Rejected):
        fetch(server, '/p', 'sha256:' + '0' * 64, tmp_path, token_file)


def test_a_digest_is_required(tmp_path, token_file):
    with pytest.raises(Invalid):
        source.fetch('http://xana-backend/p', '', str(tmp_path / 'x'), token_file=token_file)


def test_a_tampered_archive(archive, tmp_path):
    """Scenario: A tampered archive."""
    tampered = str(tmp_path / 'tampered.kms.zip')
    with zipfile.ZipFile(archive.path) as src, zipfile.ZipFile(tampered, 'w') as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == 'knowledge.ttl':
                data += b'# changed\n'
            dst.writestr(info, data)

    with pytest.raises(Rejected) as raised:
        source.verify(tampered, None, str(tmp_path / 'tree'))
    assert 'knowledge.ttl' in str(raised.value)


def test_copied_in(archive, tmp_path):
    """Scenario: Copied in."""
    incoming = tmp_path / 'incoming'
    incoming.mkdir()

    def arrive():
        os.link(archive.path, incoming / 'package.kms.zip')
        (incoming / '.complete').write_text('')
    timer = threading.Timer(0.3, arrive)
    timer.start()

    assert source.wait_copy(str(incoming), timeout=5, poll=0.05) == str(incoming / 'package.kms.zip')


def test_nothing_copied(tmp_path):
    """Scenario: Nothing copied."""
    with pytest.raises(Rejected) as raised:
        source.wait_copy(str(tmp_path), timeout=0.2, poll=0.05)
    assert 'no package arrived' in str(raised.value)


def test_marker_without_archive(tmp_path):
    (tmp_path / '.complete').write_text('')

    with pytest.raises(Rejected):
        source.wait_copy(str(tmp_path), timeout=0.2, poll=0.05)
