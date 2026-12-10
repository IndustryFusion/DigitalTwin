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

"""The context broker, as the model target uses it (contracts/context-broker).

Only operations the contract names: an entity read (200 or 404), batch
create, batch upsert with options=update, batch delete. Batch results are read
as the contract states them: 201/204 = every entity succeeded, 207 = those
under `success` succeeded and every other one was refused. A delete that the
broker refuses with ResourceNotFound counts as gone.

The token comes from the deployer's own Keycloak client (client credentials).
"""

import time
from urllib.parse import quote

import requests

NOT_FOUND = 'ResourceNotFound'


class BrokerError(Exception):
    pass


class Broker:
    def __init__(self, url, token_url, client_id, client_secret, chunk=100, timeout=60):
        self.url = url.rstrip('/') + '/ngsi-ld/v1'
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.chunk = chunk
        self.timeout = timeout
        self.session = requests.Session()
        self._token, self._expires = None, 0

    def _auth(self):
        if self._token is None or time.time() > self._expires - 30:
            answer = self.session.post(self.token_url, timeout=self.timeout, data={
                'grant_type': 'client_credentials', 'client_id': self.client_id,
                'client_secret': self.client_secret})
            if answer.status_code != 200:
                raise BrokerError(f'no token for the client {self.client_id}: '
                                  f'{answer.status_code} {answer.text[:200]}')
            body = answer.json()
            self._token = body['access_token']
            self._expires = time.time() + int(body.get('expires_in', 60))
        return {'Authorization': f'Bearer {self._token}'}

    def _batches(self, items):
        for start in range(0, len(items), self.chunk):
            yield items[start:start + self.chunk]

    def _post(self, operation, body, query=''):
        headers = dict(self._auth(), **{'Content-Type': 'application/ld+json'})
        answer = self.session.post(f'{self.url}/entityOperations/{operation}{query}',
                                   json=body, headers=headers, timeout=self.timeout)
        if answer.status_code in (200, 201, 204):
            return None
        if answer.status_code == 207:
            return answer.json()
        raise BrokerError(f'{operation}: {answer.status_code} {answer.text[:300]}')

    @staticmethod
    def _split(ids, result):
        """(succeeded, {id: error type}) of a batch result."""
        if result is None:
            return list(ids), {}
        errors = {e.get('entityId'): (e.get('error') or {}).get('type', '')
                  for e in result.get('errors') or []}
        success = set(result.get('success') or [])
        ok = [i for i in ids if i in success and i not in errors]
        refused = {i: errors.get(i, 'not reported') for i in ids if i not in ok}
        return ok, refused

    def existing(self, ids):
        found = set()
        for eid in sorted(ids):
            answer = self.session.get(f'{self.url}/entities/{quote(eid, safe="")}',
                                      headers=dict(self._auth(), Accept='application/json'),
                                      timeout=self.timeout)
            if answer.status_code == 200:
                found.add(eid)
            elif answer.status_code != 404:
                raise BrokerError(f'read {eid}: {answer.status_code} {answer.text[:300]}')
        return found

    def create(self, entities):
        created = []
        for batch in self._batches(list(entities)):
            ids = [e['id'] for e in batch]
            ok, _ = self._split(ids, self._post('create', batch))
            created.extend(ok)
        return created

    def upsert_update(self, entities):
        for batch in self._batches(list(entities)):
            ids = [e['id'] for e in batch]
            _, refused = self._split(ids, self._post('upsert', batch, '?options=update'))
            if refused:
                raise BrokerError('upsert refused: ' + ', '.join(f'{i} ({t})' for i, t in refused.items()))

    def delete(self, ids):
        gone = []
        for batch in self._batches(list(ids)):
            ok, refused = self._split(batch, self._post('delete', batch))
            gone.extend(ok)
            gone.extend(i for i, kind in refused.items() if kind.endswith(NOT_FOUND))
        return gone
