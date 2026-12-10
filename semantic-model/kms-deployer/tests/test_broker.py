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
            stand.requests.append(('GET', self.path, self.headers.get('Authorization')))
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
            ids = body if op == 'delete' else [e['id'] for e in body]
            ok = [i for i in ids if i not in stand.refuse]
            if op == 'create':
                ok = [i for i in ok if i not in stand.entities]
                for e in body:
                    if e['id'] in ok:
                        stand.entities[e['id']] = e
            elif op == 'upsert':
                for e in body:
                    if e['id'] in ok:
                        stand.entities.setdefault(e['id'], {}).update(e)
            elif op == 'delete':
                missing = [i for i in ok if i not in stand.entities]
                for i in ok:
                    stand.entities.pop(i, None)
                ok = [i for i in ok if i not in missing]
                errors = [{'entityId': i, 'error': {'type': 'https://uri.etsi.org/ngsi-ld/errors/ResourceNotFound'}}
                          for i in missing]
                errors += [{'entityId': i, 'error': {'type': 'BadRequestData'}} for i in ids if i in stand.refuse]
                if errors:
                    self._send(207, {'success': ok, 'errors': errors})
                else:
                    self._send(204)
                return
            refused = [i for i in ids if i not in ok]
            if refused:
                self._send(207, {'success': ok, 'errors': [{'entityId': i, 'error': {'type': 'X'}}
                                                          for i in refused]})
            elif op == 'create':
                self._send(201, ok)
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
    broker.create([{'id': 'urn:a', 'type': 'T'}])
    broker.existing({'urn:a'})

    assert stand.token_requests[0]['client_id'] == ['kms-deployer']
    assert stand.token_requests[0]['grant_type'] == ['client_credentials']
    assert all(r[2] == 'Bearer T' for r in stand.requests)
    assert len(stand.token_requests) == 1


def test_existing(stand):
    stand.entities = {'urn:a': {'id': 'urn:a'}, 'urn:x y': {'id': 'urn:x y'}}

    assert client(stand).existing({'urn:a', 'urn:b', 'urn:x y'}) == {'urn:a', 'urn:x y'}


def test_create_in_chunks_returns_what_succeeded(stand):
    stand.entities = {'urn:3': {'id': 'urn:3'}}
    stand.refuse = {'urn:4'}
    entities = [{'id': f'urn:{i}', 'type': 'T', '@context': 'https://c'} for i in range(5)]

    created = client(stand, chunk=2).create(entities)

    assert sorted(created) == ['urn:0', 'urn:1', 'urn:2']
    posts = [r for r in stand.requests if r[0] == 'POST']
    assert len(posts) == 3
    assert all(r[3] == 'application/ld+json' for r in posts)


def test_upsert_uses_update(stand):
    client(stand).upsert_update([{'id': 'urn:a', 'type': 'T'}])

    assert stand.requests[-1][1] == '/ngsi-ld/v1/entityOperations/upsert?options=update'


def test_upsert_refused_raises(stand):
    stand.refuse = {'urn:a'}

    with pytest.raises(BrokerError) as raised:
        client(stand).upsert_update([{'id': 'urn:a', 'type': 'T'}])
    assert 'urn:a' in str(raised.value)


def test_delete_counts_a_missing_entity_as_gone(stand):
    stand.entities = {'urn:a': {'id': 'urn:a'}}

    assert sorted(client(stand).delete(['urn:a', 'urn:b'])) == ['urn:a', 'urn:b']
    assert stand.entities == {}


def test_delete_refused_is_not_gone(stand):
    stand.entities = {'urn:a': {}, 'urn:b': {}}
    stand.refuse = {'urn:b'}

    assert client(stand).delete(['urn:a', 'urn:b']) == ['urn:a']


def test_an_unexpected_status_raises(stand):
    broker = Broker(stand.url + '/nowhere', token_url=f'{stand.url}/token',
                    client_id='c', client_secret='s')
    with pytest.raises(BrokerError):
        broker.create([{'id': 'urn:a'}])
