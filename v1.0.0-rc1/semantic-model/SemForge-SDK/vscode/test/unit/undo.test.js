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

// The undo state when history requests are answered out of order (#1221): a
// refresh that a newer one overtook returns the newer answer, so Undo resolves
// with the state after its step. Runs without VS Code: `vscode` and the views'
// refresh are stand-ins.

const assert = require('node:assert');
const Module = require('node:module');
const path = require('node:path');
const { test } = require('node:test');

const contexts = {};
const item = { show() { this.shown = true; }, hide() { this.shown = false; } };
const vscodeStub = {
  StatusBarAlignment: { Left: 1 },
  window: {
    createStatusBarItem: () => item,
    showInformationMessage() {},
    showWarningMessage() {},
    showErrorMessage() {},
    setStatusBarMessage() {}
  },
  commands: {
    registerCommand: () => ({ dispose() {} }),
    executeCommand: async (name, key, value) => {
      if (name === 'setContext') {
        contexts[key] = value;
      }
    }
  },
  workspace: { textDocuments: [], onDidSaveTextDocument: () => ({ dispose() {} }) }
};
const stubs = { vscode: vscodeStub, [path.join(__dirname, '..', '..', 'src', 'rename.js')]: { refreshViews() {} } };
const load = Module._load;
Module._load = function (request, parent, isMain) {
  if (request === 'vscode') {
    return stubs.vscode;
  }
  const resolved = parent ? (() => {
    try {
      return Module._resolveFilename(request, parent, isMain);
    } catch (error) {
      return request;
    }
  })() : request;
  return stubs[resolved] || load.apply(this, arguments);
};
const { register } = require('../../src/undo');

/** A language client whose history answers wait until the test releases them, in any order. */
function heldClient() {
  const held = [];
  return {
    held,
    sendRequest(method) {
      if (method === 'semforge/history') {
        return new Promise((resolve) => held.push(resolve));
      }
      return Promise.resolve({ ok: true, undone: 'SemForge: change a.jsonld' });
    }
  };
}

const BEFORE = { ok: true, mode: 'own', undo: 'SemForge: change a.jsonld', redo: null };
const AFTER = { ok: true, mode: 'own', undo: null, redo: 'SemForge: change a.jsonld' };

function setUp() {
  const client = heldClient();
  const session = { uri: 'file:///pkg', directory: '/pkg', onDidChange: () => ({ dispose() {} }) };
  const undo = register({ subscriptions: [] }, { client }, session);
  client.held.shift()({ ok: true, mode: 'own', undo: 'SemForge: change a.jsonld' });  // the one at registration
  return { client, undo };
}

const tick = () => new Promise((resolve) => setImmediate(resolve));

test('an overtaken refresh resolves with the newer answer', async () => {
  const { client, undo } = setUp();
  await tick();
  const first = undo.refresh();
  const second = undo.refresh();
  client.held[0](BEFORE);                // the older request is answered first
  let firstState;
  first.then((state) => { firstState = state; });
  await tick();
  assert.strictEqual(firstState, undefined, 'the overtaken refresh waits for the newer answer');
  client.held[1](AFTER);
  assert.deepStrictEqual(await first, AFTER);
  assert.deepStrictEqual(await second, AFTER);
  assert.deepStrictEqual(undo.state(), AFTER);
  assert.strictEqual(contexts['semforge.canRedo'], true);
  assert.strictEqual(contexts['semforge.canUndo'], false);
});

test('Undo resolves with the state after its step when a refresh overtakes its own', async () => {
  const { client, undo } = setUp();
  await tick();
  const done = undo.undo();
  await tick();
  client.held.shift()(BEFORE);           // step(): the state before, with the package's root
  await tick();
  await tick();
  // step() now awaits its refresh; a burst of verdicts starts another one.
  const burst = undo.refresh();
  const [own, newer] = client.held.splice(0, 2);
  let atResolution;
  done.then(() => { atResolution = undo.state(); });
  own(BEFORE);                           // its own refresh is answered first, with the older state
  for (let i = 0; i < 5; i++) {
    await tick();
  }
  assert.strictEqual(atResolution, undefined, 'Undo waits for the newer answer');
  newer(AFTER);
  const result = await done;
  assert.ok(result.ok);
  assert.deepStrictEqual(atResolution, AFTER, 'Undo resolves with the state after its step');
  assert.ok(atResolution.redo, 'and redoable');
  assert.deepStrictEqual(await burst, AFTER);
});
