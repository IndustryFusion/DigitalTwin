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
"""The NGSI-LD core contexts from the repository, never from uri.etsi.org (#1420).

Every tool that reads JSON-LD with rdflib fetches a document's remote @context through one function,
rdflib.plugins.shared.jsonld.context.source_to_json. install() wraps it:

- a URL listed in the manifest (semantic-model/SemForge-SDK/semforge/package/contexts/manifest.json) is answered
  with the vendored file, after its sha256 is checked;
- any other uri.etsi.org URL fails with VendoredContextMissing instead of reaching the network;
- other hosts (the IndustryFusion contexts, a KMS's base URI) are fetched as before, unless
  VENDORED_CONTEXTS_STRICT=1, which refuses every remote context: the mode that shows what an air-gapped
  installation would still need.

Only the standard library and rdflib, so that every tool can import it from this directory.
"""

import hashlib
import json
import os

import rdflib
from rdflib.plugins.shared.jsonld import context as _jsonld_context

ETSI = 'https://uri.etsi.org/'
ETSI_HTTP = 'http://uri.etsi.org/'  # the same contexts, named by http (#1456)
_DEFAULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, 'SemForge-SDK', 'semforge',
                            'package', 'contexts')
_RDFLIB_ORIGINAL = _jsonld_context.source_to_json
# rdflib 7 returns (document, base) from source_to_json, rdflib 6 the document alone: shacl2flink and the SDK pin
# 7.1.1, opcua 6.3.2 and dataservice 6.2.0.
RETURNS_PAIR = int(rdflib.__version__.split('.')[0]) >= 7
_loaded = {}


class VendoredContextMissing(Exception):
    """A remote JSON-LD context that may not be fetched: not vendored, or refused by the strict mode."""


def data_dir():
    """Where the vendored files and their manifest are: VENDORED_CONTEXTS_DIR, else SemForge's package data."""
    return os.path.abspath(os.environ.get('VENDORED_CONTEXTS_DIR') or _DEFAULT_DIR)


def manifest():
    """url -> {file, sha256, ...} of every vendored context."""
    with open(os.path.join(data_dir(), 'manifest.json'), encoding='utf-8') as handle:
        return json.load(handle)['contexts']


def strict():
    return os.environ.get('VENDORED_CONTEXTS_STRICT', '').lower() in ('1', 'true', 'yes')


def vendored(url):
    """The parsed document vendored for url, None when url is not in the manifest."""
    entry = manifest().get(url)
    if entry is None:
        return None
    key = (data_dir(), url, entry['file'], entry['sha256'])         # a changed manifest is checked again
    if key in _loaded:
        return _loaded[key]
    with open(os.path.join(data_dir(), entry['file']), 'rb') as handle:
        content = handle.read()
    if 'sha256:' + hashlib.sha256(content).hexdigest() != entry['sha256']:
        raise VendoredContextMissing(f"{url}: the vendored file {entry['file']} does not match its sha256 in "
                                     f"{os.path.join(data_dir(), 'manifest.json')}")
    _loaded[key] = json.loads(content)
    return _loaded[key]


def resolve(url):
    """The document for a remote url, or None when it is to be fetched as before."""
    https = ETSI + url[len(ETSI_HTTP):] if url.startswith(ETSI_HTTP) else url
    document = vendored(https)
    if document is not None:
        return document
    if https.startswith(ETSI):
        raise VendoredContextMissing(
            f'{url} is not vendored: add it to semantic-model/SemForge-SDK/semforge/package/contexts and its '
            f'manifest.json, so that no build or test depends on uri.etsi.org')
    if strict():
        raise VendoredContextMissing(f'{url} is a remote context, and VENDORED_CONTEXTS_STRICT refuses every one')
    return None


def install():
    """Wrap rdflib's context fetch. Idempotent."""
    current = _jsonld_context.source_to_json
    if getattr(current, '_vendored_contexts', False):
        return
    # The SemForge SDK serves the same manifest with its own offline rules (its tests pin a context and expect the
    # offline scope to check it); when its wrapper is installed already, it stays the outermost one.
    if getattr(current, '_semforge_cached', False):
        return

    def source_to_json(source, *args, **kwargs):
        if isinstance(source, str) and source.startswith(('http://', 'https://')):
            document = resolve(source)
            if document is not None:
                return (document, None) if RETURNS_PAIR else document
        return current(source, *args, **kwargs)

    source_to_json._vendored_contexts = True
    _jsonld_context.source_to_json = source_to_json
