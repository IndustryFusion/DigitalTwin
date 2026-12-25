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

// Switched-off shapes (semforge-sdk/switched-off-shapes): the trees say so and
// carry a row that opens what switched it off; pages show a badge; Switch on
// asks, sends the request and refreshes. Runs without VS Code: `vscode` is a
// stand-in.

const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');

const commands = {};
const executed = [];
const shown = { info: [], error: [], warning: [] };
const opened = [];
let decorations;
let answer = 'Switch on';
const State = { None: 0, Collapsed: 1, Expanded: 2 };
class TreeItem {
  constructor(label, collapsibleState) { this.label = label; this.collapsibleState = collapsibleState; }
}
const vscodeStub = {
  TreeItem,
  TreeItemCollapsibleState: State,
  ThemeIcon: class { constructor(id, color) { this.id = id; this.color = color; } },
  ThemeColor: class { constructor(id) { this.id = id; } },
  MarkdownString: class { constructor(text) { this.value = text || ''; } appendMarkdown(more) { this.value += more; return this; } },
  FileDecoration: class { constructor(badge, tooltip, color) { Object.assign(this, { badge, tooltip, color }); } },
  Uri: { from: (parts) => Object.assign({ toString: () => `${parts.scheme}:${parts.path}` }, parts) },
  Position: class { constructor(line, character) { Object.assign(this, { line, character }); } },
  Selection: class { constructor(a, b) { Object.assign(this, { a, b }); } },
  Range: class { constructor(a, b) { Object.assign(this, { a, b }); } },
  TextEditorRevealType: { InCenter: 2 },
  workspace: {
    openTextDocument: async (file) => { opened.push(file); return { file }; },
    getConfiguration: () => ({ get: () => undefined })
  },
  window: {
    registerFileDecorationProvider: (given) => { decorations = given; return { dispose() {} }; },
    showTextDocument: async () => ({ selection: undefined, revealRange() {} }),
    showInformationMessage: (text) => { shown.info.push(text); },
    showErrorMessage: (text) => { shown.error.push(text); },
    showWarningMessage: async (text, options) => { shown.warning.push(options.detail); return answer; }
  },
  commands: {
    registerCommand: (name, run) => { commands[name] = run; return { dispose() {} }; },
    executeCommand: async (name, argument) => { executed.push([name, argument]); }
  }
};
const load = Module._load;
Module._load = function (request) {
  return request === 'vscode' ? vscodeStub : load.apply(this, arguments);
};
const switchedoff = require('../../src/switchedoff');
const html = require('../../src/switchedoffhtml');

const SHAPE = 'https://example.org/shacl/CutterShape';
const OVERRIDE = { shape: SHAPE, path: [], kind: 'shape', by: 'override', override: 0,
  text: 'ex:CutterShape: deactivated', reason: 'not used here', definedAt: '/pkg/kms.yaml:11',
  component: '', canSwitchOn: true };
const OWN = { shape: SHAPE, path: ['https://example.org/hasCartridge'], kind: 'property',
  by: 'statement', definedAt: '/pkg/shacl.ttl:42', component: '', canSwitchOn: true };
const SHIPPED = { shape: SHAPE, path: [], kind: 'shape', by: 'statement',
  definedAt: '/pkg/.semforge/components/example-0123+ab/shacl.ttl:7', component: 'example',
  canSwitchOn: false };

test('what switched it off, in words', () => {
  assert.strictEqual(html.describe(OVERRIDE),
    'by the override ex:CutterShape: deactivated in kms.yaml (not used here)');
  assert.strictEqual(html.describe(OWN), 'by sh:deactivated true in shacl.ttl');
  assert.match(html.describe(SHIPPED), /by the component example itself \(shacl\.ttl\); a component is read-only/);
  assert.strictEqual(html.describe(undefined), '');
});

test('the switched-off row says so and gets one row beneath it', () => {
  const shape = { kind: 'shape', label: 'ex:CutterShape', shape: SHAPE,
    switchedOff: Object.assign({ here: true }, OVERRIDE), children: [] };
  const within = { kind: 'attribute', label: 'hasCartridge', shape: SHAPE,
    switchedOff: Object.assign({ here: false }, OVERRIDE), children: [] };
  shape.children.push(within);
  switchedoff.withMarkers([shape]);
  switchedoff.withMarkers([shape]);                // once only
  assert.strictEqual(shape.children.length, 2);
  const marker = shape.children[0];
  assert.ok(switchedoff.isMarker(marker) && !switchedoff.isMarker(shape));
  assert.strictEqual(within.children.length, 0);   // within: no row of its own

  const item = switchedoff.decorate(new TreeItem(shape.label, State.None), shape, SHAPE);
  assert.match(item.description, /^switched off/);
  assert.strictEqual(item.collapsibleState, State.Collapsed);
  assert.match(item.tooltip, /Switched off by the override ex:CutterShape: deactivated/);
  const dim = switchedoff.decorate(Object.assign(new TreeItem('hasCartridge', State.None),
    { description: 'required' }), within, 'k');
  assert.strictEqual(dim.description, 'required');
  assert.match(dim.tooltip, /Within what is switched off/);

  switchedoff.register({ subscriptions: [] }, {}, {}, () => {}, {});
  assert.strictEqual(decorations.provideFileDecoration(item.resourceUri).badge, '⊘');
  assert.strictEqual(decorations.provideFileDecoration(dim.resourceUri).color.id, 'disabledForeground');
  assert.strictEqual(decorations.provideFileDecoration({ scheme: 'file', path: '/x' }), undefined);

  const row = switchedoff.markerItem(marker, 'file:///pkg');
  assert.strictEqual(row.contextValue, 'switchedOffCanSwitchOn');
  assert.strictEqual(row.command.command, 'semforge.showSwitchedOff');
  assert.match(row.description, /override ex:CutterShape/);
  const locked = switchedoff.markerItem(switchedoff.markerRow({ switchedOff: SHIPPED }), 'file:///pkg');
  assert.strictEqual(locked.contextValue, 'switchedOff');
  assert.doesNotMatch(locked.tooltip, /Switch on/);
});

test('a row that is not switched off is left as it is', () => {
  const item = new TreeItem('other', State.None);
  assert.deepStrictEqual(switchedoff.decorate(item, { label: 'other' }), new TreeItem('other', State.None));
  assert.strictEqual(switchedoff.decorate(item, undefined), item);
});

test('a page shows the badge, its link and Switch on', () => {
  const here = Object.assign({ here: true }, OVERRIDE);
  const badge = html.badge(here, 'data-row="3"', 'rule');
  assert.match(badge, /⊘ switched off/);
  assert.match(badge, /data-action="ruleShowSwitchedOff" data-row="3">override</);
  assert.match(badge, /data-action="ruleSwitchOn" data-row="3">switch on</);
  assert.match(html.badge(Object.assign({ here: true }, OWN), ''), /data-action="showSwitchedOff" >where</);
  assert.doesNotMatch(html.badge(Object.assign({ here: true }, SHIPPED), ''), /switch on/);
  assert.strictEqual(html.badge(Object.assign({ here: false }, OVERRIDE), ''), '');
  assert.match(html.badge(Object.assign({ here: false }, OVERRIDE), '', 'rule', true), /switched off/);
  assert.strictEqual(html.badge(undefined, ''), '');
  assert.strictEqual(html.rowClass(here), 'off-here');
  assert.strictEqual(html.rowClass(Object.assign({ here: false }, OVERRIDE)), 'off');
  assert.strictEqual(html.rowClass(undefined), '');
});

test('a badge\'s click reaches the command with its mark', async () => {
  executed.length = 0;
  const mark = Object.assign({ here: true }, OVERRIDE);
  const scopes = [];
  const handled = await switchedoff.pageAction({ command: 'checkSwitchOn', row: 1 }, 'file:///pkg',
    (scope, at) => { scopes.push([scope, at.row]); return mark; });
  assert.ok(handled);
  assert.deepStrictEqual(scopes, [['check', 1]]);
  assert.deepStrictEqual(executed, [['semforge.switchOn', { packageUri: 'file:///pkg', mark }]]);
  assert.ok(await switchedoff.pageAction({ command: 'showSwitchedOff', row: 0 }, 'u', () => undefined));
  assert.strictEqual(executed.length, 1);
  assert.strictEqual(await switchedoff.pageAction({ command: 'attribute' }, 'u', () => mark), false);
});

test('Show what switched it off opens it', async () => {
  switchedoff.register({ subscriptions: [] }, {}, {}, () => {}, {});
  opened.length = 0;
  assert.ok(await commands['semforge.showSwitchedOff']({ mark: OVERRIDE }));
  assert.deepStrictEqual(opened, ['/pkg/kms.yaml']);
  assert.strictEqual(await commands['semforge.showSwitchedOff']({ raw: {} }), false);
  assert.strictEqual(await commands['semforge.showSwitchedOff'](undefined), false);
});

test('Switch on asks, sends what switched it off and refreshes', async () => {
  const sent = [];
  let reply = { ok: true, switchedOn: 'override ex:CutterShape: deactivated removed' };
  const client = { sendRequest: async (method, params) => { sent.push([method, params]); return reply; } };
  let refreshed = 0;
  let pageRefreshed = 0;
  // A page behind another editor is drawn again when it is shown.
  const hidden = { panel: { visible: false }, flushRefresh() {}, refresh: () => { throw new Error('drawn hidden'); } };
  switchedoff.register({ subscriptions: [] }, { client }, { uri: 'file:///pkg' }, () => { refreshed += 1; },
    { shape: { refresh: () => { pageRefreshed += 1; } }, type: hidden, none: undefined });

  answer = 'Switch on';
  const done = await commands['semforge.switchOn']({ raw: { switchedOff: OVERRIDE } });
  assert.ok(done.ok);
  assert.deepStrictEqual(sent.pop(), ['semforge/switchOn',
    { uri: 'file:///pkg', shape: SHAPE, path: [], override: 0 }]);
  assert.match(shown.warning.pop(), /The override ex:CutterShape: deactivated is removed from kms\.yaml/);
  assert.strictEqual(refreshed, 1);
  assert.strictEqual(pageRefreshed, 1);
  assert.strictEqual(hidden.staleWhileHidden, true);

  await commands['semforge.switchOn']({ packageUri: 'file:///other', mark: Object.assign({ query: 'SELECT' }, OWN) },
    { confirmed: true });
  assert.deepStrictEqual(sent.pop(), ['semforge/switchOn',
    { uri: 'file:///other', shape: SHAPE, path: ['https://example.org/hasCartridge'], query: 'SELECT' }]);

  answer = undefined;
  assert.strictEqual(await commands['semforge.switchOn']({ mark: OWN }), undefined);
  assert.match(shown.warning.pop(), /sh:deactivated true is removed from shacl\.ttl/);
  assert.strictEqual(sent.length, 0);

  assert.strictEqual(await commands['semforge.switchOn']({ mark: SHIPPED }), undefined);
  assert.match(shown.info.pop(), /nothing here to switch on/);

  answer = 'Switch on';
  reply = { ok: false, error: 'the overrides in kms.yaml changed since this was shown' };
  assert.strictEqual(await commands['semforge.switchOn']({ mark: OVERRIDE }), undefined);
  assert.match(shown.error.pop(), /overrides in kms\.yaml changed/);
  assert.strictEqual(refreshed, 2);                 // the confirmed one above, not the refused one
});

test('Switch on without a language server says so', async () => {
  switchedoff.register({ subscriptions: [] }, {}, { uri: 'file:///pkg' }, () => {}, {});
  answer = 'Switch on';
  assert.strictEqual(await commands['semforge.switchOn']({ mark: OVERRIDE }), undefined);
  assert.match(shown.error.pop(), /language server is not running/);
});
