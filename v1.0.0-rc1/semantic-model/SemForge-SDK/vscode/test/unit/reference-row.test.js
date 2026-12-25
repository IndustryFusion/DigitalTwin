/*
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

// The case page's "Remove what … points at, with its subtree…" (#1218): it is
// offered by the row's target alone, and acts only on the row the clicked page
// showed. Runs without VS Code: `vscode` is a stand-in.

const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');

const load = Module._load;
Module._load = function (request) {
  return request === 'vscode' ? {} : load.apply(this, arguments);
};
const { sameRowShown, renderCasePage } = require('../../src/casepage');

const CARD = { id: 'urn:plasmacutter:1', file: '/k/model-instance.jsonld', position: 0, digest: 'd1',
  type: 'plasmacutter', violations: [], node: { kind: 'entity' },
  attributes: [{ name: 'hasFilter', term: 'hasFilter', kind: 'ngsi-ld:Relationship', value: 'urn:filter:2',
    target: 'urn:filter:2', violations: [], children: [], node: { kind: 'dataset' } }] };
const ROW = CARD.attributes[0];
const SHOWN = { digest: 'd1', file: CARD.file, position: 0, id: CARD.id, target: 'urn:filter:2' };

test('the row the page showed is acted on', () => {
  assert.strictEqual(sameRowShown(SHOWN, CARD, ROW, CARD.file), true);
});

test('a row of an older page is refused', () => {
  for (const [what, changed] of [['another file', { file: '/k/other.jsonld' }],
    ['another position', { position: 1 }], ['another entity', { id: 'urn:plasmacutter:2' }],
    ['another target', { target: 'urn:filter:1' }], ['no digest', { digest: undefined }]]) {
    assert.strictEqual(sameRowShown(Object.assign({}, SHOWN, changed), CARD, ROW, CARD.file), false, what);
  }
  assert.strictEqual(sameRowShown(undefined, CARD, ROW, CARD.file), false, 'nothing shown');
});

test('the page carries what a row menu sends', () => {
  const html = renderCasePage({ ok: true, kind: 'model', claims: [], unasserted: [],
    files: [{ path: CARD.file, relative: 'model-instance.jsonld', role: 'model', sharedBy: [], cards: [CARD] }] },
    { nonce: 'n' });
  assert.match(html, /data-rowmenu="0\.0\.0" data-target="urn:filter:2"/);
  assert.match(html, /data-card="0\.0" data-id="urn:plasmacutter:1" data-digest="d1" data-file="\/k\/model-instance\.jsonld" data-position="0"/);
  assert.match(html, /target\.closest\('\.card'\)/, 'the row menu sends its card along');
});
