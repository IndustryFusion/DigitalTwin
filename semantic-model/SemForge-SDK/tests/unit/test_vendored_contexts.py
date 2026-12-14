#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Outside the offline scopes too, the SDK answers the NGSI-LD core contexts from contexts/manifest.json and never
fetches one from uri.etsi.org (#1420)."""

import json
import os

import pytest
from rdflib.plugins.shared.jsonld import context as jsonld_context

from semforge.package import context as context_module
from semforge.package.context import VendoredContextMissing, install_context_cache, vendored_context
from semforge.package.offline import PINNED, PINNED_DIR

V18 = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld'


@pytest.fixture
def network(monkeypatch, tmp_path):
    """rdflib's fetch replaced by a recorder, the SDK's wrapper installed fresh around it, an empty user cache."""
    calls = []

    def fake(source, *args, **kwargs):
        if isinstance(source, str) and source.startswith(('http://', 'https://')):
            calls.append(source)
            return {'@context': {'remote': 'https://example.org/remote#'}}, None
        raise AssertionError(source)
    monkeypatch.setattr(jsonld_context, 'source_to_json', fake)
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path))
    monkeypatch.delenv('VENDORED_CONTEXTS_STRICT', raising=False)
    monkeypatch.setattr(context_module, '_fetched', {})
    monkeypatch.setattr(context_module, '_vendored', {})
    install_context_cache()
    return calls


def test_pinned_is_the_manifest():
    with open(os.path.join(PINNED_DIR, 'manifest.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)['contexts']
    assert PINNED == {url: (entry['file'], entry['sha256']) for url, entry in manifest.items()}
    assert V18 in PINNED


def test_a_vendored_url_is_answered_without_the_network(network):
    document, _ = jsonld_context.source_to_json(V18)
    assert document == vendored_context(V18)
    assert network == []


def test_an_unvendored_etsi_url_is_refused_by_name(network):
    url = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld'
    with pytest.raises(VendoredContextMissing) as raised:
        jsonld_context.source_to_json(url)
    assert url in str(raised.value)
    assert network == []


def test_the_http_form_of_a_vendored_url_is_answered_without_the_network(network):
    document, _ = jsonld_context.source_to_json(V18.replace('https://', 'http://', 1))
    assert document == vendored_context(V18)
    assert network == []


def test_the_http_form_of_an_unvendored_etsi_url_is_refused_by_name(network):
    url = 'http://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld'
    with pytest.raises(VendoredContextMissing) as raised:
        jsonld_context.source_to_json(url)
    assert url in str(raised.value)
    assert network == []


def test_another_host_is_still_fetched(network):
    url = 'https://industryfusion.github.io/contexts/v0.1/context.jsonld'
    document, _ = jsonld_context.source_to_json(url)
    assert document == {'@context': {'remote': 'https://example.org/remote#'}}
    assert network == [url]


def test_strict_mode_refuses_another_host(network, monkeypatch):
    monkeypatch.setenv('VENDORED_CONTEXTS_STRICT', '1')
    with pytest.raises(VendoredContextMissing):
        jsonld_context.source_to_json('https://industryfusion.github.io/contexts/v0.1/context.jsonld')
    assert network == []


def test_a_vendored_file_that_drifted_is_refused(monkeypatch):
    monkeypatch.setattr(context_module, '_vendored', {})
    name, _ = PINNED[V18]
    monkeypatch.setitem(PINNED, V18, (name, 'sha256:' + '0' * 64))
    with pytest.raises(VendoredContextMissing) as raised:
        vendored_context(V18)
    assert 'sha256' in str(raised.value)


def test_an_unvendored_url_has_no_vendored_document():
    assert vendored_context('https://industryfusion.github.io/contexts/v0.1/context.jsonld') is None


def test_a_changed_pin_is_checked_again(monkeypatch):
    """A document read once is not answered from memory when its pin changes (publish refuses a drifted copy)."""
    monkeypatch.setattr(context_module, '_vendored', {})
    assert vendored_context(V18) is not None
    name, _ = PINNED[V18]
    monkeypatch.setitem(PINNED, V18, (name, 'sha256:' + '0' * 64))
    with pytest.raises(VendoredContextMissing):
        vendored_context(V18)
