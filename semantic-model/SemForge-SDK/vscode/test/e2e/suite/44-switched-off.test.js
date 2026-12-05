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

// Switched-off shapes (semforge-sdk/switched-off-shapes), driven through the
// extension: a component's shape switched off by an override, marked in the
// Shapes view and on its page, the link followed to kms.yaml, and Switch on
// from the page; then a property shape of the package's own shapes switched
// off in its file, marked in Constraints by Type, and switched on from there.

const assert = require('assert');
const childProcess = require('child_process');
const fs = require('fs');
const path = require('path');
const vscode = require('vscode');
const { WORKSPACE, PACKAGE_URI, OPCUA, semforge, row, rows, until, answering,
  componentSlice } = require('./helpers');

const NAME = 'opcua-pumps-slice';
const FILTER = 'https://industryfusion.github.io/contexts/example/v0/base_shacl/FilterShape';
const CARTRIDGE = '            sh:path iffBaseEntities:hasCartridge ;\n';

/** `semforge override …` in the package, as an author runs it. */
function cli(...args) {
  const python = vscode.workspace.getConfiguration('semforge').get('pythonPath');
  const sdk = path.resolve(vscode.extensions.getExtension('industryfusion.semforge').extensionPath, '..');
  return childProcess.execFileSync(python, ['-m', 'semforge', ...args], { cwd: WORKSPACE,
    env: Object.assign({}, process.env, { PYTHONPATH: sdk }), encoding: 'utf-8' });
}

/** A tree row, asked again until it is there: the tree follows the files. */
async function fresh(tree, refresh, predicate, what) {
  return until(async () => {
    await vscode.commands.executeCommand(refresh);
    return (await rows(tree)).find((node) => predicate(node.raw));
  }, what, 90000);
}

const kms = () => fs.readFileSync(path.join(WORKSPACE, 'kms.yaml'), 'utf-8');

describe('A switched-off shape', () => {
  it('is marked, links to its override, and switches on', async function () {
    this.timeout(300000);
    assert.ok(OPCUA, 'the OPC UA pump slice beside the kms');
    const api = await semforge();
    const shapes = api.trees.shapes;
    const source = componentSlice(NAME);
    const window = vscode.window;
    const open = window.showOpenDialog;
    try {
      window.showOpenDialog = async () => [vscode.Uri.file(source)];
      const added = await vscode.commands.executeCommand('semforge.addComponent');
      assert.ok(added && added.ok, JSON.stringify(added));
      const theirs = await row(shapes, (raw) => raw.kind === 'shape' && raw.origin === NAME && raw.shape,
        'a shape of the component');
      const shape = theirs.raw.shape;

      // Switched off by an override, the way an author declares one.
      cli('override', shape, '--deactivate', '--reason', 'not used here');
      assert.match(kms(), /deactivate: true/);
      const off = await fresh(shapes, 'semforge.refreshShapes', (raw) => raw.kind === 'shape' &&
        raw.shape === shape && raw.switchedOff && raw.switchedOff.here, 'the shape marked switched off');
      assert.strictEqual(off.raw.switchedOff.by, 'override');
      assert.ok(off.raw.switchedOff.canSwitchOn);
      const item = await shapes.getTreeItem(off);
      assert.match(String(item.description), /^switched off/);
      assert.match(String(item.tooltip && (item.tooltip.value || item.tooltip)), /override .* in kms\.yaml/);
      const [marker] = await shapes.getChildren(off);
      assert.strictEqual(marker.raw.kind, 'switchedOffMarker');
      assert.strictEqual((await shapes.getTreeItem(marker)).contextValue, 'switchedOffCanSwitchOn');

      // Its page: the marker in the header; its link opens kms.yaml at the overrides.
      await vscode.commands.executeCommand('semforge.openShapePage', { raw: { shape }, packageUri: PACKAGE_URI });
      await until(() => api.pages.shape.page && api.pages.shape.page.iri === shape &&
        api.pages.shape.page.switchedOff, 'the shape page, switched off');
      assert.match(api.pages.shape.panel.webview.html, /⊘ switched off/);
      await api.pages.shape.receive({ command: 'pageShowSwitchedOff' });
      const editor = await until(() => {
        const active = vscode.window.activeTextEditor;
        return active && active.document.fileName.endsWith('kms.yaml') ? active : undefined;
      }, 'kms.yaml opened');
      const line = Number(api.pages.shape.page.switchedOff.definedAt.split(':').pop());
      assert.match(editor.document.lineAt(line - 1).text, /^overrides:/);

      // Switch on, from the page.
      const asked = answering([{ kind: 'warning', button: 'Switch on' }]);
      try {
        await api.pages.shape.receive({ command: 'pageSwitchOn' });
      } finally {
        asked.restore();
      }
      assert.doesNotMatch(kms(), /deactivate: true/);
      await fresh(shapes, 'semforge.refreshShapes', (raw) => raw.kind === 'shape' && raw.shape === shape &&
        !raw.switchedOff, 'the shape no longer marked');
      // The page, behind kms.yaml since the link was followed, brought back.
      api.pages.shape.panel.reveal();
      await until(() => api.pages.shape.page && api.pages.shape.page.iri === shape &&
        !api.pages.shape.page.switchedOff && !/⊘ switched off/.test(api.pages.shape.panel.webview.html),
      'the page without the marker');
    } finally {
      window.showOpenDialog = open;
      fs.rmSync(source, { recursive: true, force: true });
    }
  });

  it('is marked in the package\'s own shapes and switches on from Constraints by Type', async function () {
    this.timeout(300000);
    const api = await semforge();
    const constraints = api.trees.constraints;
    const file = path.join(WORKSPACE, 'shacl.ttl');
    const before = fs.readFileSync(file, 'utf-8');
    assert.ok(before.includes(CARTRIDGE), 'the filter\'s cartridge in the shapes');
    try {
      fs.writeFileSync(file, before.replace(CARTRIDGE, `            sh:deactivated true ;\n${CARTRIDGE}`));
      const off = await fresh(constraints, 'semforge.refreshTree', (raw) => raw.shape === FILTER &&
        raw.switchedOff && raw.switchedOff.here, 'the cartridge marked switched off');
      assert.strictEqual(off.raw.switchedOff.by, 'statement');
      assert.match(off.raw.switchedOff.definedAt, /shacl\.ttl:\d+$/);
      const [marker] = await constraints.getChildren(off);
      assert.strictEqual(marker.raw.kind, 'switchedOffMarker');

      // Switch on, from the row's menu: confirmed by the menu itself.
      const done = await vscode.commands.executeCommand('semforge.switchOn', marker, { confirmed: true });
      assert.ok(done && done.ok, JSON.stringify(done));
      const after = fs.readFileSync(file, 'utf-8');
      assert.ok(!after.includes('sh:deactivated'), 'the statement removed');
      assert.strictEqual(after.replace(/\s+/g, ' '), before.replace(/\s+/g, ' '), 'nothing else changed');
      await until(async () => {
        await vscode.commands.executeCommand('semforge.refreshTree');
        const all = await rows(constraints);
        return all.some((node) => node.raw.shape === FILTER) && !all.some((node) => node.raw.switchedOff);
      }, 'nothing marked any more', 90000);
    } finally {
      fs.writeFileSync(file, before);
    }
  });
});
