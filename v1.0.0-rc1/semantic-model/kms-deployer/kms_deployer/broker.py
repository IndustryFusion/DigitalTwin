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

Only operations the contract names: an entity read (200 or 404) and the batch
upsert with options=update. Besides, `context_problem` has the broker load a
JSON-LD context by a read that names it, so that the import can refuse a context the
broker can't use before it writes. Batch results are read as the contract states
them: 201/204 = every entity succeeded, 207 = those under `success` succeeded
and every other one was refused.

The token comes from the deployer's own Keycloak client (client credentials).
"""

import time
from urllib.parse import quote

import requests


JSONLD_CONTEXT_REL = 'http://www.w3.org/ns/json-ld#context'
# The entity type of the read that makes the broker load a context; no entity has it.
PROBE_TYPE = 'https://industryfusion.github.io/kms-deployer/ContextCheck'


class BrokerError(Exception):
    pass


def _error_type(answer):
    try:
        body = answer.json()
    except ValueError:
        return ''
    return str(body.get('type', '')) if isinstance(body, dict) else ''


class Broker:
    def __init__(self, url, token_url, client_id, client_secret, chunk=100, timeout=60, context_timeout=30):
        self.url = url.rstrip('/') + '/ngsi-ld/v1'
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.chunk = chunk
        self.timeout = timeout
        self.context_timeout = context_timeout   # per context URL, for the broker and for the deployer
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

    def context_problem(self, url):
        """Why the broker can't load the JSON-LD context at `url`, or None when it can.

        The broker decides: a read naming the context in a Link header makes it load the
        context as it does for a write, with its own network, egress policy, proxy and
        cache, and changes nothing. When it can't, the deployer loads the URL itself to say
        why; that load only explains, its reach is not the broker's."""
        link = f'<{url}>; rel="{JSONLD_CONTEXT_REL}"; type="application/ld+json"'
        try:
            answer = self.session.get(f'{self.url}/entities', params={'type': PROBE_TYPE, 'limit': 1},
                                      headers=dict(self._auth(), Accept='application/json', Link=link),
                                      timeout=self.context_timeout)
        except requests.Timeout:
            return f'the broker did not answer within {self.context_timeout:g} s'
        if answer.status_code == 200:
            return None
        kind = _error_type(answer)
        if not kind.endswith('/LdContextNotAvailable'):
            raise BrokerError(f'checking the context {url}: {answer.status_code} {answer.text[:300]}')
        found = self.load_context(url)
        if found:
            return f'the broker cannot load it; from the deployer it is {found}'
        return ("the broker cannot load it, though the deployer can: the broker's network does not reach "
                "this address (inside the cluster the broker reaches only the ingress' external URLs)")

    def load_context(self, url):
        """What is wrong with the context at `url` as the deployer loads it, or None: it must
        answer 200 with a JSON object that holds an "@context"."""
        try:
            answer = self.session.get(url, timeout=self.context_timeout, headers={
                'Accept': 'application/ld+json, application/json;q=0.9, */*;q=0.1'})
        except requests.Timeout:
            return f'not reachable within {self.context_timeout:g} s'
        except requests.RequestException as exc:
            return f'not reachable ({type(exc).__name__})'
        kind = (answer.headers.get('Content-Type') or 'no content type').split(';')[0].strip()
        if answer.status_code != 200:
            return f'HTTP {answer.status_code} ({kind})'
        try:
            body = answer.json()
        except ValueError:
            return f'not JSON: HTTP 200 with {kind}'
        if not isinstance(body, dict) or '@context' not in body:
            return f'JSON without an "@context" ({kind})'
        return None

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

    def upsert_update(self, entities):
        for batch in self._batches(list(entities)):
            ids = [e['id'] for e in batch]
            _, refused = self._split(ids, self._post('upsert', batch, '?options=update'))
            if refused:
                raise BrokerError('upsert refused: ' + ', '.join(f'{i} ({t})' for i, t in refused.items()))
