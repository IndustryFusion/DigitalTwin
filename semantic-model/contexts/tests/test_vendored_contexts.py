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
"""The vendored NGSI-LD contexts (#1420): a known uri.etsi.org URL is served from the repository, an unknown one
fails by name instead of reaching the network, other hosts are fetched as before unless strict mode is on."""

import hashlib
import json
import os
import sys

import pytest
import rdflib
from rdflib.plugins.shared.jsonld import context as jsonld_context

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import vendored_contexts as vc  # noqa: E402

V18 = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld'


def document_of(answer):
    """The document in source_to_json's answer, whichever rdflib (7: a pair, 6: the document)."""
    return answer[0] if isinstance(answer, tuple) else answer


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """Every test starts with rdflib's own fetch function and no strict mode."""
    monkeypatch.setattr(jsonld_context, 'source_to_json', vc._RDFLIB_ORIGINAL)
    monkeypatch.delenv('VENDORED_CONTEXTS_STRICT', raising=False)
    vc._loaded.clear()
    yield


@pytest.fixture
def network(monkeypatch):
    """A stand-in for the network: every remote fetch is recorded and answered with a small context."""
    calls = []

    real = vc._RDFLIB_ORIGINAL

    def fake(source, *args, **kwargs):
        if not (isinstance(source, str) and source.startswith(('http://', 'https://'))):
            return real(source, *args, **kwargs)
        calls.append(source)
        document = {'@context': {'remote': 'https://example.org/remote#'}}
        return (document, None) if vc.RETURNS_PAIR else document
    monkeypatch.setattr(vc, '_RDFLIB_ORIGINAL', fake)
    monkeypatch.setattr(jsonld_context, 'source_to_json', fake)
    return calls


def test_the_manifest_names_existing_files_with_their_sha256():
    manifest = vc.manifest()
    assert V18 in manifest
    for url, entry in manifest.items():
        assert url.startswith('https://uri.etsi.org/ngsi-ld/')
        with open(os.path.join(vc.data_dir(), entry['file']), 'rb') as handle:
            assert 'sha256:' + hashlib.sha256(handle.read()).hexdigest() == entry['sha256'], url


def test_a_known_etsi_url_is_served_from_the_repository(network):
    vc.install()
    document = document_of(jsonld_context.source_to_json(V18))
    assert '@context' in document and 'Property' in json.dumps(document)
    assert network == []


def test_rdflib_parses_a_document_naming_the_core_context_without_the_network(network):
    vc.install()
    graph = rdflib.Graph().parse(data=json.dumps({
        '@context': V18, 'id': 'urn:x:1', 'type': 'Thing',
        'name': {'type': 'Property', 'value': 'a'}}), format='json-ld')
    assert len(graph) > 0
    assert network == []


def test_an_unknown_etsi_url_fails_by_name_instead_of_fetching(network):
    vc.install()
    url = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld'
    with pytest.raises(vc.VendoredContextMissing) as raised:
        jsonld_context.source_to_json(url)
    assert url in str(raised.value) and 'semforge/package/contexts' in str(raised.value)
    assert network == []


def test_the_http_form_of_a_known_etsi_url_is_served_from_the_repository(network):
    vc.install()
    http = V18.replace('https://', 'http://', 1)
    assert document_of(jsonld_context.source_to_json(http)) == document_of(jsonld_context.source_to_json(V18))
    assert network == []


def test_the_http_form_of_an_unknown_etsi_url_fails_by_name(network):
    vc.install()
    url = 'http://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld'
    with pytest.raises(vc.VendoredContextMissing) as raised:
        jsonld_context.source_to_json(url)
    assert url in str(raised.value)
    assert network == []


def test_another_host_is_fetched_as_before(network):
    vc.install()
    url = 'https://industryfusion.github.io/contexts/v0.1/context.jsonld'
    document = document_of(jsonld_context.source_to_json(url))
    assert document == {'@context': {'remote': 'https://example.org/remote#'}}
    assert network == [url]


def test_strict_mode_refuses_every_remote_context(network, monkeypatch):
    monkeypatch.setenv('VENDORED_CONTEXTS_STRICT', '1')
    vc.install()
    with pytest.raises(vc.VendoredContextMissing) as raised:
        jsonld_context.source_to_json('https://industryfusion.github.io/contexts/v0.1/context.jsonld')
    assert 'VENDORED_CONTEXTS_STRICT' in str(raised.value)
    assert network == []
    document = document_of(jsonld_context.source_to_json(V18))            # a vendored one still works
    assert '@context' in document


def test_a_local_file_is_not_touched(tmp_path, network):
    vc.install()
    path = tmp_path / 'context.jsonld'
    path.write_text(json.dumps({'@context': {'a': 'https://example.org/a#'}}))
    document = document_of(jsonld_context.source_to_json(str(path)))
    assert document == {'@context': {'a': 'https://example.org/a#'}}
    assert network == []


def test_a_file_that_does_not_match_its_sha256_is_refused(tmp_path, monkeypatch, network):
    for name in os.listdir(vc.data_dir()):
        if name.endswith('.jsonld') or name == 'manifest.json':
            (tmp_path / name).write_bytes(open(os.path.join(vc.data_dir(), name), 'rb').read())
    (tmp_path / vc.manifest()[V18]['file']).write_text('{"@context": {}}')
    monkeypatch.setenv('VENDORED_CONTEXTS_DIR', str(tmp_path))
    vc.install()
    with pytest.raises(vc.VendoredContextMissing) as raised:
        jsonld_context.source_to_json(V18)
    assert 'sha256' in str(raised.value)


def test_install_is_idempotent():
    vc.install()
    first = jsonld_context.source_to_json
    vc.install()
    assert jsonld_context.source_to_json is first


@pytest.mark.parametrize('pair', [True, False])
def test_the_answer_has_the_shape_of_the_installed_rdflib(monkeypatch, network, pair):
    """rdflib 7 returns (document, base), rdflib 6 the document alone (opcua and dataservice pin 6.x)."""
    monkeypatch.setattr(vc, 'RETURNS_PAIR', pair)
    vc.install()
    answer = jsonld_context.source_to_json(V18)
    document = answer[0] if pair else answer
    assert '@context' in document
    if pair:
        assert isinstance(answer, tuple) and answer[1] is None
    else:
        assert isinstance(answer, dict)


def test_the_sdk_wrapper_stays_outermost(monkeypatch):
    """SemForge serves the manifest itself, with its offline checks: installed after it, this loader steps aside."""
    def sdk(source, *args, **kwargs):
        return {'@context': {}}, None
    sdk._semforge_cached = True
    monkeypatch.setattr(jsonld_context, 'source_to_json', sdk)
    vc.install()
    assert jsonld_context.source_to_json is sdk
