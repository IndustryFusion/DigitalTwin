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
// What the end-to-end tests wait on, without VS Code: `vscode` is a stand-in.
// A page hidden behind another tab asks for its verdicts only when it is shown;
// waited on unseen, it never settled (#1631, nightly 51258650543).
const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');
const load = Module._load;
Module._load = function (request) {
  return request === 'vscode'
    ? { Uri: { file: (path) => ({ toString: () => `file://${path}` }) } }
    : load.apply(this, arguments);
};
// The helpers read where the e2e workspace is when they load.
process.env.SEMFORGE_E2E_WORKSPACE = process.env.SEMFORGE_E2E_WORKSPACE || require('node:os').tmpdir();
const { pageSettled } = require('../e2e/suite/helpers');
const { EntityPages } = require('../../src/casepage');

test('a page hidden behind another tab is brought into view before it is waited on', async () => {
  // Shown, it asks again, and its verdicts come in: what onDidChangeViewState does.
  const pages = { page: { verdicts: { state: 'evaluating' } }, busy: 0, refreshPending: false };
  pages.panel = {
    visible: false,
    reveal() { this.visible = true; setTimeout(() => { pages.page.verdicts.state = 'ready'; }, 20); }
  };
  const settled = await pageSettled(pages, 'the case page', 2000);
  assert.strictEqual(pages.panel.visible, true);
  assert.strictEqual(settled.verdicts.state, 'ready');
});

test('what the e2e reports when a page doesn\'t settle is read from the page in front', () => {
  // The two pages sit behind one object: what it doesn't hand on, it reports as never set.
  const pages = new EntityPages({});
  pages.cases.draws = 3;
  pages.cases.loaded = 3;
  pages.cases.verdictsTimer = 'armed';
  assert.strictEqual(pages.draws, 3);
  assert.strictEqual(pages.loaded, 3);
  assert.strictEqual(pages.verdictsTimer, 'armed');
});
