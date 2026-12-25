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

// The Main page and a test case page, each with a panel of its own: which one
// is opened, and which one answers what is asked of "the page". Runs without
// VS Code: `vscode` is a stand-in, the two panels are plain objects.

const assert = require('node:assert');
const Module = require('node:module');
const { test } = require('node:test');

const load = Module._load;
Module._load = function (request) {
  return request === 'vscode' ? {} : load.apply(this, arguments);
};
const { EntityPages } = require('../../src/casepage');

function pages() {
  const made = new EntityPages({});
  const said = [];
  for (const [name, one] of [['main', made.main], ['cases', made.cases]]) {
    one.show = async (packageUri, caseFile) => {
      one.panel = one.panel || { active: false };
      one.page = { file: caseFile, kind: name === 'main' ? 'model' : 'case' };
      said.push(`${name} show ${caseFile}`);
    };
    one.receive = async (message) => said.push(`${name} ${message.command}`);
    one.render = async () => said.push(`${name} render`);
    one.refresh = () => said.push(`${name} refresh`);
    one.verdictsArrived = () => said.push(`${name} verdicts`);
  }
  return { made, said };
}

test('the Main page and a test case open in panels of their own', async () => {
  const { made, said } = pages();
  await made.show('file:///kms', '@model');
  await made.show('file:///kms', '/kms/examples/a.jsonld');
  assert.deepStrictEqual(said, ['main show @model', 'cases show /kms/examples/a.jsonld']);
  assert.notStrictEqual(made.main.panel, made.cases.panel);
  assert.strictEqual(made.main.page.kind, 'model', 'the Main page stays');
});

test('the page in front answers, else the one shown last', async () => {
  const { made, said } = pages();
  await made.show('file:///kms', '/kms/examples/a.jsonld');
  await made.show('file:///kms', '@model');
  assert.strictEqual(made.page.kind, 'model', 'shown last');
  made.cases.panel.active = true;
  assert.strictEqual(made.page.kind, 'case', 'in front');
  await made.receive({ command: 'edit' });
  await made.render();
  assert.deepStrictEqual(said.slice(-2), ['cases edit', 'cases render']);
  made.main.panel.active = true;                 // both said to be: the one shown last
  assert.strictEqual(made.page.kind, 'model');
  made.landed = { entity: 'urn:x' };             // written through to that one
  assert.deepStrictEqual(made.main.landed, { entity: 'urn:x' });
  made.main.drawn = true;
  assert.strictEqual(made.drawn, true, 'every state of a page reads through');
  assert.strictEqual(made.clientHolder, made.main.clientHolder);
});

test('a change refreshes both, and the verdicts reach both', () => {
  const { made, said } = pages();
  made.refresh();
  made.verdictsArrived({});
  assert.deepStrictEqual(said, ['main refresh', 'cases refresh', 'main verdicts', 'cases verdicts']);
});
