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

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const jsonld = require('jsonld');
const vc = require('../lib/vendoredContexts.js');

const V18 = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v1.8.jsonld';

describe('Test vendoredContexts (#1420)', function () {
  afterEach(function () {
    delete process.env.VENDORED_CONTEXTS_STRICT;
    delete process.env.VENDORED_CONTEXTS_DIR;
  });

  it('answers a vendored URL from the repository', function () {
    const document = vc.resolve(V18);
    assert.ok(document['@context'], 'a context document');
  });

  it('refuses an unvendored uri.etsi.org URL by name', function () {
    const url = 'https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld';
    assert.throws(() => vc.resolve(url), (error) => error instanceof vc.VendoredContextMissing && error.message.includes(url));
  });

  it('answers the http form of a vendored URL from the repository', function () {
    assert.deepStrictEqual(vc.resolve(V18.replace('https://', 'http://')), vc.resolve(V18));
  });

  it('refuses the http form of an unvendored uri.etsi.org URL by name', function () {
    const url = 'http://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context-v9.9.jsonld';
    assert.throws(() => vc.resolve(url), (error) => error instanceof vc.VendoredContextMissing && error.message.includes(url));
  });

  it('leaves another host to the network, unless strict', function () {
    const url = 'https://industryfusion.github.io/contexts/v0.1/context.jsonld';
    assert.strictEqual(vc.resolve(url), null);
    process.env.VENDORED_CONTEXTS_STRICT = '1';
    assert.throws(() => vc.resolve(url), vc.VendoredContextMissing);
  });

  it('refuses a vendored file that does not match its sha256', function () {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vc-'));
    const manifest = JSON.parse(fs.readFileSync(path.join(vc.dataDir(), 'manifest.json'), 'utf-8'));
    fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
    fs.writeFileSync(path.join(dir, manifest.contexts[V18].file), '{"@context": {}}');
    process.env.VENDORED_CONTEXTS_DIR = dir;
    assert.throws(() => vc.resolve(V18), /sha256/);
  });

  it('lets jsonld.js expand a document naming the core context without the network', async function () {
    const fallback = { calls: [] };
    const loader = vc.jsonldDocumentLoader({ documentLoaders: { node: () => async (url) => { fallback.calls.push(url); throw new Error('network'); } } });
    const expanded = await jsonld.expand({ '@context': V18, id: 'urn:x:1', type: 'Thing' }, { documentLoader: loader });
    assert.strictEqual(expanded[0]['@id'], 'urn:x:1');
    assert.deepStrictEqual(fallback.calls, []);
  });

  it('lets the context parser load the core context without the network', async function () {
    const fallback = { calls: [], load: async (url) => { fallback.calls.push(url); throw new Error('network'); } };
    const loader = new vc.VendoredDocumentLoader(fallback);
    const document = await loader.load(V18);
    assert.ok(document['@context']);
    assert.deepStrictEqual(fallback.calls, []);
  });
});
