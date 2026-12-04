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

// A package built on a component (semforge-sdk/components-editor), driven
// through the extension: the OPC UA pump slice added as a component of the
// kms package, its entities in the model tree dimmed and read-only, an
// attribute added to one of them written to the package's own model and shown
// composed, Hide components keeping only that, and the package assembled.

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const vscode = require('vscode');
const { WORKSPACE, OPCUA, semforge, request, row, rows, until, answering } = require('./helpers');

const NAME = 'opcua-pumps-slice';
const ATTRIBUTE = 'http://opcfoundation.org/UA/Pumps/hasTestAttribute';
const PORT_TYPE = 'DrivePortType';

/** The pump slice as a package of its own: a name and a version, as a component needs. */
function slice() {
  const target = fs.mkdtempSync(path.join(os.tmpdir(), 'semforge-slice-'));
  fs.cpSync(OPCUA, target, { recursive: true, dereference: true,
    filter: (source) => !source.split(path.sep).includes('.semforge') });
  const legacy = path.join(target, 'semforge.yaml');
  const namespaces = fs.existsSync(legacy) ? fs.readFileSync(legacy, 'utf-8') : '';
  fs.rmSync(legacy, { force: true });
  fs.writeFileSync(path.join(target, 'kms.yaml'), `name: ${NAME}\nversion: 1.0.0\nformat: 1\n${namespaces}`);
  return target;
}

describe('A package built on a component', () => {
  it('shows the component read-only, adds to it in its own files, hides it, assembles', async function () {
    this.timeout(300000);
    assert.ok(OPCUA, 'the OPC UA pump slice beside the kms');
    const api = await semforge();
    const provider = api.trees.model.provider || api.trees.model;
    const source = slice();
    const out = fs.mkdtempSync(path.join(os.tmpdir(), 'semforge-assembled-'));
    const window = vscode.window;
    const open = window.showOpenDialog;
    try {
      // Add component…: the dialog answered with the slice's directory.
      window.showOpenDialog = async () => [vscode.Uri.file(source)];
      const added = await vscode.commands.executeCommand('semforge.addComponent');
      assert.ok(added && added.ok, JSON.stringify(added));
      assert.strictEqual(added.name, NAME);
      assert.ok(fs.existsSync(path.join(WORKSPACE, 'components', `${NAME}-1.0.0.kms.zip`)), 'vendored');

      // The component's entity: dimmed, read-only, its file the component's.
      const port = await row(provider, (raw) => raw.kind === 'entity' && raw.origin === NAME &&
        String(raw.entity_type || raw.entityType || '').endsWith(PORT_TYPE), 'a component entity of the slice');
      const item = await provider.getTreeItem(port);
      assert.strictEqual(item.resourceUri && item.resourceUri.scheme, 'semforge-readonly');
      assert.strictEqual(item.contextValue, 'componentEntity');
      assert.ok(String(port.raw.file).includes(path.join('.semforge', 'components')), port.raw.file);

      // An attribute added to it is the package's own: a fragment with its id.
      const done = await request(api, 'semforge/addAttribute', { entity: port.raw.entity,
        name: ATTRIBUTE, value: 7, file: port.raw.file });
      assert.ok(done && done.ok !== false, JSON.stringify(done));
      const own = JSON.parse(fs.readFileSync(path.join(WORKSPACE, 'model-instance.jsonld'), 'utf-8'));
      assert.ok(own.some((entity) => entity.id === port.raw.entity && entity[ATTRIBUTE]), 'the fragment');
      await vscode.commands.executeCommand('semforge.refreshModel');
      const composed = await row(provider, (raw) => raw.kind === 'entity' &&
        raw.entity === port.raw.entity && raw.extended === NAME, 'the entity, composed');
      const children = await provider.getChildren(composed);
      assert.ok(children.some((child) => !child.raw.origin && JSON.stringify(child.raw).includes('hasTestAttribute')),
        'the added attribute under it, editable');
      assert.ok(children.some((child) => child.raw.origin === NAME), 'the component\'s attributes, read-only');

      // Hide components: the package's own additions only.
      await vscode.commands.executeCommand('semforge.hideComponents');
      const hidden = await until(async () => {
        const all = await rows(provider);
        return all.some((node) => node.raw.entity === port.raw.entity) &&
          !all.some((node) => node.raw.origin) ? all : undefined;
      }, 'only the package\'s own rows');
      assert.ok(hidden.length > 0);
      await vscode.commands.executeCommand('semforge.showComponents');
      await row(provider, (raw) => raw.origin === NAME, 'the component\'s rows back');

      // Assemble into one package…: the directory, then the inline context.
      window.showOpenDialog = async () => [vscode.Uri.file(out)];
      const session = answering([{ kind: 'pick', labelStarts: '$(file-code)' },
        { kind: 'message', button: undefined }]);
      let assembled;
      try {
        assembled = await vscode.commands.executeCommand('semforge.assemblePackage');
      } finally {
        session.restore();
      }
      assert.ok(assembled && assembled.ok, JSON.stringify(assembled));
      assert.ok(fs.existsSync(assembled.archive), 'the .kms.zip');
      const model = JSON.parse(fs.readFileSync(path.join(assembled.folder, 'model-instance.jsonld'), 'utf-8'));
      const joined = model.filter((entity) => entity.id === port.raw.entity);
      assert.strictEqual(joined.length, 1, 'one entity, joined');
      assert.ok(joined[0][ATTRIBUTE] || JSON.stringify(joined[0]).includes('hasTestAttribute'));
    } finally {
      window.showOpenDialog = open;
      await vscode.commands.executeCommand('semforge.showComponents');
      fs.rmSync(source, { recursive: true, force: true });
      fs.rmSync(out, { recursive: true, force: true });
    }
  });
});
