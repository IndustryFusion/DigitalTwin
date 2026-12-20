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

"""The broker client against an in-process NGSI-LD stand-in."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from kms_deployer.broker import Broker, BrokerError


class Stand:
    def __init__(self):
        self.entities = {}
        self.requests = []
        self.refuse = set()          # ids a batch refuses
        self.token_requests = []
        self.links = []              # the Link headers of context checks
        self.files = {}              # path -> (status, content type, body bytes): served as they are
        self.unloadable = set()      # context URLs the broker answers LdContextNotAvailable for
        self.probe_delay = 0         # seconds the broker takes to answer a context check
        self.probe_status = None     # another status the broker answers a context check with


def handler_for(stand):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body=None):
            data = b'' if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            length = int(self.headers.get('Content-Length') or 0)
            return self.rfile.read(length)

        def do_GET(self):
            if self.path in stand.files:
                status, kind, data = stand.files[self.path]
                stand.requests.append(('FILE', self.path, self.headers.get('Accept')))
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            stand.requests.append(('GET', self.path, self.headers.get('Authorization')))
            link = self.headers.get('Link')
            if urlparse(self.path).path == '/ngsi-ld/v1/entities' and link:
                stand.links.append(link)
                time.sleep(stand.probe_delay)
                url = link.split('>', 1)[0].lstrip('<')
                if stand.probe_status:
                    self._send(stand.probe_status, {'type': 'https://uri.etsi.org/ngsi-ld/errors/InternalError'})
                elif url in stand.unloadable:
                    self._send(503, {'type': 'https://uri.etsi.org/ngsi-ld/errors/LdContextNotAvailable',
                                     'detail': 'status code: 500'})
                else:
                    self._send(200, [])
                return
            eid = unquote(urlparse(self.path).path.rsplit('/', 1)[1])
            if eid in stand.entities:
                self._send(200, stand.entities[eid])
            else:
                self._send(404, {'type': 'https://uri.etsi.org/ngsi-ld/errors/ResourceNotFound'})

        def do_POST(self):
            raw = self._body()
            url = urlparse(self.path)
            if url.path == '/token':
                stand.token_requests.append(parse_qs(raw.decode()))
                self._send(200, {'access_token': 'T', 'expires_in': 300})
                return
            stand.requests.append(('POST', self.path, self.headers.get('Authorization'),
                                   self.headers.get('Content-Type')))
            if not url.path.startswith('/ngsi-ld/v1/entityOperations/'):
                self._send(404, {'type': 'NotFound'})
                return
            body = json.loads(raw)
            op = url.path.rsplit('/', 1)[1]
            ids = [e['id'] for e in body]
            ok = [i for i in ids if i not in stand.refuse]
            created = [i for i in ok if i not in stand.entities]
            if op == 'upsert':
                for e in body:
                    if e['id'] in ok:
                        stand.entities.setdefault(e['id'], {}).update(e)
            refused = [i for i in ids if i not in ok]
            if refused:
                errors = [{'entityId': i, 'error': {'type': 'X'}} for i in refused]
                self._send(207, {'success': ok, 'errors': errors})
            elif created:
                self._send(201, created)     # an upsert answers the ids it created
            else:
                self._send(204)
    return Handler


@pytest.fixture
def stand():
    stand = Stand()
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(stand))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stand.url = f'http://127.0.0.1:{server.server_address[1]}'
    yield stand
    server.shutdown()


def client(stand, chunk=100):
    return Broker(stand.url, token_url=f'{stand.url}/token', client_id='kms-deployer',
                  client_secret='s3cret', chunk=chunk)


def test_token_from_the_deployers_client(stand):
    """Scenario: Requests of the deployer (unit level)."""
    broker = client(stand)
    broker.upsert_update([{'id': 'urn:a', 'type': 'T'}])
    broker.existing({'urn:a'})

    assert stand.token_requests[0]['client_id'] == ['kms-deployer']
    assert stand.token_requests[0]['grant_type'] == ['client_credentials']
    assert all(r[2] == 'Bearer T' for r in stand.requests)
    assert len(stand.token_requests) == 1


def test_existing(stand):
    stand.entities = {'urn:a': {'id': 'urn:a'}, 'urn:x y': {'id': 'urn:x y'}}

    assert client(stand).existing({'urn:a', 'urn:b', 'urn:x y'}) == {'urn:a', 'urn:x y'}


def test_upsert_in_chunks(stand):
    entities = [{'id': f'urn:{i}', 'type': 'T', '@context': 'https://c'} for i in range(5)]

    client(stand, chunk=2).upsert_update(entities)

    posts = [r for r in stand.requests if r[0] == 'POST']
    assert len(posts) == 3
    assert all(r[3] == 'application/ld+json' for r in posts)
    assert sorted(stand.entities) == [f'urn:{i}' for i in range(5)]


def test_upsert_uses_update(stand):
    client(stand).upsert_update([{'id': 'urn:a', 'type': 'T'}])

    assert stand.requests[-1][1] == '/ngsi-ld/v1/entityOperations/upsert?options=update'


def test_upsert_refused_raises(stand):
    stand.refuse = {'urn:a'}

    with pytest.raises(BrokerError) as raised:
        client(stand).upsert_update([{'id': 'urn:a', 'type': 'T'}])
    assert 'urn:a' in str(raised.value)


def test_an_unexpected_status_raises(stand):
    broker = Broker(stand.url + '/nowhere', token_url=f'{stand.url}/token',
                    client_id='c', client_secret='s')
    with pytest.raises(BrokerError):
        broker.upsert_update([{'id': 'urn:a'}])


# ── Having the broker load a context (gh-1568) ─────────────────────────────────

def test_a_context_the_broker_loads(stand):
    url = 'https://example.org/good/context.jsonld'

    assert client(stand).context_problem(url) is None
    assert stand.links == [f'<{url}>; rel="http://www.w3.org/ns/json-ld#context"; type="application/ld+json"']
    probe = [r for r in stand.requests if r[0] == 'GET'][-1]
    assert probe[1].startswith('/ngsi-ld/v1/entities?type=') and probe[2] == 'Bearer T', 'a read, with the token'
    assert not [r for r in stand.requests if r[0] == 'POST'], 'nothing is written'


@pytest.mark.parametrize('status, kind, body, reason', [
    (200, 'text/html; charset=utf-8', b'<!DOCTYPE html><title>404</title>', 'not JSON: HTTP 200 with text/html'),
    (404, 'text/html', b'<html>no</html>', 'HTTP 404 (text/html)'),
    (200, 'application/json', b'{"name": "not a context"}', 'JSON without an "@context" (application/json)'),
    (200, 'application/json', b'["@context"]', 'JSON without an "@context" (application/json)'),
])
def test_a_context_the_broker_cannot_load_is_explained_by_the_deployers_own_load(stand, status, kind, body, reason):
    url = f'{stand.url}/context.jsonld'
    stand.files['/context.jsonld'] = (status, kind, body)
    stand.unloadable.add(url)

    assert client(stand).context_problem(url) == f'the broker cannot load it; from the deployer it is {reason}'


def test_a_context_only_the_deployer_reaches_is_named_out_of_the_brokers_reach(stand):
    """The broker's network decides, not the deployer's: an address inside the cluster."""
    url = f'{stand.url}/context.jsonld'
    stand.files['/context.jsonld'] = (200, 'application/ld+json', b'{"@context": {}}')
    stand.unloadable.add(url)

    problem = client(stand).context_problem(url)
    assert problem.startswith('the broker cannot load it, though the deployer can')
    assert "the ingress' external URLs" in problem


def test_an_unreachable_context_is_said_so(stand):
    url = 'http://127.0.0.1:9/context.jsonld'
    stand.unloadable.add(url)

    expected = 'the broker cannot load it; from the deployer it is not reachable (ConnectionError)'
    assert client(stand).context_problem(url) == expected


def test_a_slow_broker_is_bounded_and_named(stand):
    stand.probe_delay = 1.5
    broker = Broker(stand.url, token_url=f'{stand.url}/token', client_id='c', client_secret='s', context_timeout=0.5)

    assert broker.context_problem('https://example.org/c.jsonld') == 'the broker did not answer within 0.5 s'


def test_a_slow_context_is_bounded_and_named(stand):
    url = f'{stand.url}/slow.jsonld'
    stand.unloadable.add(url)
    broker = Broker(stand.url, token_url=f'{stand.url}/token', client_id='c', client_secret='s', context_timeout=0.5)
    stand.files['/slow.jsonld'] = (200, 'application/ld+json', b'{"@context": {}}')
    original = stand.files['/slow.jsonld']

    class Slow(dict):
        def __contains__(self, key):
            if key == '/slow.jsonld':
                time.sleep(1.5)
            return dict.__contains__(self, key)
    stand.files = Slow({'/slow.jsonld': original})

    expected = 'the broker cannot load it; from the deployer it is not reachable within 0.5 s'
    assert broker.context_problem(url) == expected


def test_another_broker_error_is_a_broker_error(stand):
    stand.probe_status = 500

    with pytest.raises(BrokerError, match='checking the context https://example.org/c.jsonld: 500'):
        client(stand).context_problem('https://example.org/c.jsonld')
