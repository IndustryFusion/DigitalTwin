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

// The Main page and a test case page side by side, each in a panel of its own.

const assert = require('assert');
const path = require('path');
const vscode = require('vscode');
const fs = require('fs');
const { WORKSPACE, PACKAGE_URI, semforge, row, until, answering } = require('./helpers');

describe('The Main page and a test case side by side', () => {
  it('stay open beside each other, and the one in front answers', async () => {
    const api = await semforge();
    const source = path.join(WORKSPACE, 'examples', 'test_FilterShape', 'bad', 'without-cartridge.jsonld');
    await vscode.commands.executeCommand('workbench.action.closeAllEditors');
    const pages = api.pages.case;
    await vscode.commands.executeCommand('semforge.openModelPage', { packageUri: PACKAGE_URI });
    await until(() => pages.main.page && pages.main.page.kind === 'model' && pages.main.panel, 'the Main page');
    await vscode.commands.executeCommand('semforge.openCasePage',
      { raw: { kind: 'example', file: source }, packageUri: PACKAGE_URI });
    await until(() => pages.cases.page && pages.cases.page.file === source, 'the test case');

    assert.ok(pages.main.panel && pages.main.page.kind === 'model', 'the Main page is still open');
    assert.notStrictEqual(pages.main.panel, pages.cases.panel, 'two panels');
    assert.strictEqual(pages.page.file, source, 'the page is the one shown last');
    const tabs = vscode.window.tabGroups.all.flatMap((group) => group.tabs.map((tab) => tab.label));
    assert.ok(tabs.includes('Entities: Main') && tabs.some((label) => label.startsWith('Test case:')),
      tabs.join());

    pages.main.panel.reveal();
    await until(() => pages.page && pages.page.kind === 'model', 'the Main page, gone to, answers');
    // Opening the Main page again keeps the test case open.
    await vscode.commands.executeCommand('semforge.openModelPage', { packageUri: PACKAGE_URI });
    assert.ok(pages.cases.panel && pages.cases.page.file === source, 'the test case stays');
    await vscode.commands.executeCommand('workbench.action.closeAllEditors');
  });

  it('a deleted test case closes its page; the Main page stays', async () => {
    const api = await semforge();
    const source = path.join(WORKSPACE, 'examples', 'test_FilterShape', 'bad', 'without-cartridge.jsonld');
    const pages = api.pages.case;
    await vscode.commands.executeCommand('semforge.openModelPage', { packageUri: PACKAGE_URI });
    await until(() => pages.main.page && pages.main.page.kind === 'model' && pages.main.panel, 'the Main page');
    await vscode.commands.executeCommand('semforge.openCasePage',
      { raw: { kind: 'example', file: source }, packageUri: PACKAGE_URI });
    await until(() => pages.cases.page && pages.cases.page.file === source && pages.cases.panel, 'the test case');
    const node = await row(api.trees.model, (raw) => raw.kind === 'example' && raw.file === source,
      'its row');
    const session = answering([{ kind: 'warning', button: 'Delete' }]);
    let done;
    try {
      done = await vscode.commands.executeCommand('semforge.deleteTestCase', node);
    } finally {
      session.restore();
    }
    assert.ok(done && done.ok, JSON.stringify(done));
    assert.ok(!fs.existsSync(source));
    await until(() => !pages.cases.panel, 'its page closed');
    assert.ok(pages.main.panel && pages.main.page.kind === 'model', 'the Main page stays');
    await vscode.commands.executeCommand('workbench.action.closeAllEditors');
  });
});
