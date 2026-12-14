/**
* Copyright (c) 2026 IndustryFusion Foundation
*
* Licensed under the Apache License, Version 2.0 (the "License");
* you may not use this file except in compliance with the License.
* You may obtain a copy of the License at
*
*    http://www.apache.org/licenses/LICENSE-2.0
*
* Unless required by applicable law or agreed to in writing, software
* distributed under the License is distributed on an "AS IS" BASIS,
* WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
* See the License for the specific language governing permissions and
* limitations under the License.
*/
'use strict';

// The NGSI-LD core contexts from the repository, never from uri.etsi.org (#1420): the same manifest the Python
// tools read (semantic-model/SemForge-SDK/semforge/package/contexts/manifest.json). A vendored URL is answered
// from its file after its sha256 is checked; any other uri.etsi.org URL fails by name; other hosts are fetched as
// before, unless VENDORED_CONTEXTS_STRICT=1, which refuses every remote context.

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { FetchDocumentLoader } = require('jsonld-context-parser');

const ETSI = 'https://uri.etsi.org/';
const ETSI_HTTP = 'http://uri.etsi.org/'; // the same contexts, named by http (#1456)

class VendoredContextMissing extends Error {}

function dataDir () {
  return process.env.VENDORED_CONTEXTS_DIR ||
    path.join(__dirname, '..', '..', '..', 'SemForge-SDK', 'semforge', 'package', 'contexts');
}

function manifest () {
  return JSON.parse(fs.readFileSync(path.join(dataDir(), 'manifest.json'), 'utf-8')).contexts;
}

function strict () {
  return ['1', 'true', 'yes'].includes((process.env.VENDORED_CONTEXTS_STRICT || '').toLowerCase());
}

// The parsed document vendored for url, null when url is not vendored.
function vendored (url) {
  const entry = manifest()[url];
  if (entry === undefined) {
    return null;
  }
  const content = fs.readFileSync(path.join(dataDir(), entry.file));
  const digest = 'sha256:' + crypto.createHash('sha256').update(content).digest('hex');
  if (digest !== entry.sha256) {
    throw new VendoredContextMissing(`${url}: the vendored file ${entry.file} does not match its sha256 in manifest.json`);
  }
  return JSON.parse(content.toString('utf-8'));
}

// The document for a remote url, or null when it is to be fetched as before.
function resolve (url) {
  const https = url.startsWith(ETSI_HTTP) ? ETSI + url.slice(ETSI_HTTP.length) : url;
  const document = vendored(https);
  if (document !== null) {
    return document;
  }
  if (https.startsWith(ETSI)) {
    throw new VendoredContextMissing(`${url} is not vendored: add it to semantic-model/SemForge-SDK/semforge/package/contexts and its manifest.json, so that no build or test depends on uri.etsi.org`);
  }
  if (strict()) {
    throw new VendoredContextMissing(`${url} is a remote context, and VENDORED_CONTEXTS_STRICT refuses every one`);
  }
  return null;
}

// For jsonld-context-parser: new ContextParser({ documentLoader: new VendoredDocumentLoader() })
class VendoredDocumentLoader {
  constructor (fallback) {
    this.fallback = fallback || new FetchDocumentLoader();
  }

  async load (url) {
    const document = resolve(url);
    return document !== null ? document : this.fallback.load(url);
  }
}

// For jsonld.js: jsonld.expand(input, { documentLoader: jsonldDocumentLoader(jsonld) })
function jsonldDocumentLoader (jsonld) {
  const fallback = jsonld.documentLoaders.node();
  return async (url) => {
    const document = resolve(url);
    if (document !== null) {
      return { contextUrl: null, document, documentUrl: url };
    }
    return fallback(url);
  };
}

module.exports = { VendoredContextMissing, VendoredDocumentLoader, jsonldDocumentLoader, resolve, vendored, dataDir };
