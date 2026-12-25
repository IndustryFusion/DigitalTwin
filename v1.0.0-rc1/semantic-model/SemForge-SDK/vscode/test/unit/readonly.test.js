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

// A component's rows (semforge-sdk/components-editor): dimmed through the
// read-only file decoration and explained, hidden by Hide components, and the
// toggle offered only for a package with components. Runs without VS Code:
// `vscode` is a stand-in.

const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');

const contexts = {};
const commands = {};
let provider;
class EventEmitter {
  constructor() { this.listeners = []; }
  get event() { return (listener) => { this.listeners.push(listener); return { dispose() {} }; }; }
  fire(value) { this.listeners.forEach((listener) => listener(value)); }
  dispose() {}
}
const vscodeStub = {
  EventEmitter,
  Uri: { from: (parts) => Object.assign({ toString: () => `${parts.scheme}:${parts.path}` }, parts) },
  MarkdownString: class { constructor(text) { this.value = text || ''; } appendMarkdown(more) { this.value += more; return this; } },
  FileDecoration: class { constructor(badge, tooltip, color) { Object.assign(this, { badge, tooltip, color }); } },
  ThemeColor: class { constructor(id) { this.id = id; } },
  window: { registerFileDecorationProvider: (given) => { provider = given; return { dispose() {} }; } },
  commands: {
    registerCommand: (name, run) => { commands[name] = run; return { dispose() {} }; },
    executeCommand: async (name, key, value) => {
      if (name === 'setContext') {
        contexts[key] = value;
      }
    }
  }
};
const load = Module._load;
Module._load = function (request) {
  return request === 'vscode' ? vscodeStub : load.apply(this, arguments);
};
const readonly = require('../../src/readonly');

test('a component\'s row is dimmed and says it is read-only', () => {
  const item = readonly.mark({ tooltip: 'hasStrength' }, { label: 'hasStrength', origin: 'example' }, 'urn:cutter:1/hasStrength');
  assert.strictEqual(item.resourceUri.scheme, 'semforge-readonly');
  assert.match(item.tooltip, /Read-only: from the component example/);
  assert.match(item.tooltip, /override/);
  readonly.register({ subscriptions: [] }, () => {});
  const decoration = provider.provideFileDecoration(item.resourceUri);
  assert.strictEqual(decoration.color.id, 'disabledForeground');
  assert.strictEqual(provider.provideFileDecoration({ scheme: 'file' }), undefined);
});

test('a composed row stays editable and says it is composed', () => {
  const item = readonly.mark({}, { label: 'urn:cutter:1', extended: 'example' });
  assert.strictEqual(item.resourceUri, undefined);
  assert.match(item.tooltip, /Composed: from the component example/);
});

test('the package\'s own row is left as it is', () => {
  const item = readonly.mark({ tooltip: 'own' }, { label: 'own' });
  assert.deepStrictEqual(item, { tooltip: 'own' });
});

test('Hide components hides a component\'s rows, not the package\'s', async () => {
  let refreshed = 0;
  readonly.register({ subscriptions: [] }, () => { refreshed += 1; });
  await commands['semforge.hideComponents']();
  assert.strictEqual(contexts['semforge.hideComponents'], true);
  assert.strictEqual(readonly.visible({ origin: 'example' }), false);
  assert.strictEqual(readonly.visible({ extended: 'example' }), true);
  assert.strictEqual(readonly.visible({}), true);
  await commands['semforge.showComponents']();
  assert.strictEqual(readonly.visible({ origin: 'example' }), true);
  assert.strictEqual(refreshed, 2);
});

test('the toggle is offered once rows from a component are seen', () => {
  readonly.state.present = false;
  readonly.seen([{ label: 'own' }], 'file:///plant');
  assert.notStrictEqual(contexts['semforge.hasComponents'], true);
  readonly.seen([{ label: 'own', children: [{ label: 'x', origin: 'example' }] }], 'file:///plant');
  assert.strictEqual(contexts['semforge.hasComponents'], true);
  // Another view of the same package without a component row keeps it.
  readonly.seen([{ label: 'own' }], 'file:///plant');
  assert.strictEqual(contexts['semforge.hasComponents'], true);
});

test('another package starts over: no toggle, its components shown', async () => {
  readonly.seen([{ label: 'x', origin: 'example' }], 'file:///plant');
  readonly.register({ subscriptions: [] }, () => {});
  await commands['semforge.hideComponents']();
  assert.strictEqual(contexts['semforge.hideComponents'], true);
  readonly.seen([{ label: 'own' }], 'file:///other');
  assert.strictEqual(contexts['semforge.hasComponents'], false);
  assert.strictEqual(contexts['semforge.hideComponents'], false);
  assert.strictEqual(readonly.visible({ origin: 'example' }), true);
});
