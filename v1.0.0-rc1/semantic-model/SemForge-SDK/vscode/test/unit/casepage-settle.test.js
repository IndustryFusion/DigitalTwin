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

// A click on the Main page or a test case page waits until the page has
// settled after what came before (#1197): a picker opened while the page still
// settled could close by itself. Runs without VS Code: `vscode` is a stand-in,
// and handle() records what reached it.

const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');

const load = Module._load;
Module._load = function (request) {
  return request === 'vscode' ? {} : load.apply(this, arguments);
};
const { CasePages, SETTLE_LIMIT_MS } = require('../../src/casepage');

const later = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function page(verdicts) {
  const lines = [];
  const made = new CasePages({ client: { outputChannel: { appendLine: (line) => lines.push(line) } } });
  made.page = verdicts ? { verdicts: { state: verdicts } } : { };
  made.handled = [];
  made.handle = async (message) => {
    made.handled.push({ command: message.command, at: Date.now(), verdicts: made.page.verdicts &&
      made.page.verdicts.state, refreshPending: !!made.refreshPending });
  };
  made.lines = lines;
  return made;
}

test('a click on a settled page is handled at once', async () => {
  const made = page('ready');
  const start = Date.now();
  await made.receive({ command: 'menu' });
  assert.strictEqual(made.handled.length, 1);
  assert.ok(made.handled[0].at - start < 50, 'no wait');
  assert.deepStrictEqual(made.lines, [], 'nothing to trace');
});

test('a click waits for the verdicts of an edit', async () => {
  const made = page('pending');
  setTimeout(() => { made.page.verdicts = { state: 'ready' }; }, 150);
  const start = Date.now();
  await made.receive({ command: 'menu' });
  assert.strictEqual(made.handled[0].verdicts, 'ready', 'handled once the verdicts are in');
  assert.ok(made.handled[0].at - start >= 140, 'it waited');
  assert.match(made.lines[0], /click waited \d+ ms for the page to settle$/);
});

test('failed verdicts count as settled', async () => {
  const made = page('failed');
  await made.receive({ command: 'menu' });
  assert.strictEqual(made.handled.length, 1);
  assert.deepStrictEqual(made.lines, []);
});

test('a click waits for a refresh that is pending', async () => {
  const made = page('ready');
  made.refreshPending = true;
  setTimeout(() => { made.refreshPending = false; }, 100);
  await made.receive({ command: 'pick', index: 0 });
  assert.strictEqual(made.handled[0].refreshPending, false);
});

test('a page that does not settle holds a click up for the limit only', async () => {
  const made = page('pending');
  const start = Date.now();
  await made.receive({ command: 'menu' });
  const waited = made.handled[0].at - start;
  assert.ok(waited >= SETTLE_LIMIT_MS - 10 && waited < SETTLE_LIMIT_MS + 500, `waited ${waited} ms`);
  assert.match(made.lines[0], /not settled \(verdicts pending, busy 0, refresh pending false, drawn true\), went on/);
});

test('a click sent from inside a handled message goes straight through', async () => {
  const made = page('ready');
  const inner = [];
  made.handle = async (message) => {
    if (message.command === 'menu') {
      made.page.verdicts = { state: 'pending' };    // as when an edit is under way
      const start = Date.now();
      await made.receive({ command: 'chosen' });
      inner.push(Date.now() - start);
    }
  };
  await made.receive({ command: 'menu' });
  assert.ok(inner[0] < 50, `the nested click waited ${inner[0]} ms`);
});

test('what a page tells about itself does not wait', async () => {
  const made = page('pending');
  made.flushRefresh = () => {};
  const start = Date.now();
  await made.receive({ command: 'editing', open: true });
  await made.receive({ command: 'landed', entity: 'urn:x' });
  await made.receive({ command: 'idle' });
  assert.ok(Date.now() - start < 50);
  assert.deepStrictEqual(made.handled.map((h) => h.command), ['idle']);
});

test('a click waits until the latest draw of the page has loaded', async () => {
  const made = page('ready');
  made.draws = 2;
  made.loaded = 1;                     // the redraw's webview is still loading
  setTimeout(() => made.receive({ command: 'loaded', draw: 2 }), 120);
  const start = Date.now();
  await made.receive({ command: 'menu' });
  assert.ok(made.handled[0].at - start >= 110, 'it waited for the page to load');
  assert.strictEqual(made.loaded, 2);
});

test('the loaded notice is not a click: it is not handled and does not wait', async () => {
  const made = page('pending');
  const start = Date.now();
  await made.receive({ command: 'loaded', draw: 1 });
  assert.ok(Date.now() - start < 50);
  assert.deepStrictEqual(made.handled, []);
});

test('the page says when it has loaded, with the number of its draw', () => {
  const { renderCasePage } = require('../../src/casepage');
  const html = renderCasePage({ ok: true, kind: 'model', files: [], claims: [], unasserted: [] },
    { nonce: 'n', draw: 7 });
  assert.match(html, /vscode\.postMessage\(\{ command: 'loaded', draw: 7 \}\);\s*<\/script>/);
});

test('the limit is about a second', () => {
  assert.ok(SETTLE_LIMIT_MS > 0 && SETTLE_LIMIT_MS <= 1000);
});


// The run's end is announced once. A page whose answer came after that notice
// still said "evaluating…" and waited for good (nightly 50605506479): it asks
// again by itself until the verdicts are in.
function waiting(state, visible = true) {
  const made = page(state);
  made.panel = { visible };
  made.refreshes = 0;
  made.refresh = () => { made.refreshes += 1; };
  return made;
}

test('a page left evaluating asks again by itself', async () => {
  const made = waiting('evaluating');
  made.recheckVerdicts(30);
  await later(80);
  assert.strictEqual(made.refreshes, 1);
});

test('a page with its verdicts in does not ask again', async () => {
  for (const state of ['ready', 'failed']) {
    const made = waiting(state);
    made.recheckVerdicts(30);
    await later(80);
    assert.strictEqual(made.refreshes, 0, state);
  }
});

test('a hidden page, or one with a refresh pending, does not ask twice', async () => {
  const hidden = waiting('evaluating', false);
  hidden.recheckVerdicts(30);
  const pending = waiting('pending');
  pending.refreshPending = true;
  pending.busy = 1;
  pending.recheckVerdicts(30);
  await later(80);
  assert.strictEqual(hidden.refreshes, 0);
  assert.strictEqual(pending.refreshes, 0);
});

test('a page hidden when its second ask is due asks when it is shown again', async () => {
  // It skipped, and nothing asked after: "evaluating" for good (#1631).
  const hidden = waiting('evaluating', false);
  hidden.recheckVerdicts(30);
  await later(80);
  assert.strictEqual(hidden.refreshes, 0);
  assert.strictEqual(hidden.staleWhileHidden, true);
});

test('verdicts that arrive in time cancel the second ask', async () => {
  const made = waiting('evaluating');
  made.recheckVerdicts(60);
  made.page.verdicts = { state: 'ready' };
  await later(100);
  assert.strictEqual(made.refreshes, 0);
});
