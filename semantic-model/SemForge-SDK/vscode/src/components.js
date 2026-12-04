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

/*
 * Components: the packages this one is built on.
 *
 * Add component… takes a .kms.zip or a package directory -- what the OPC UA
 * tools write -- and vendors it, read-only. Update component… swaps it for a
 * new version and shows what that does here. Assemble… writes the package and
 * its components as ONE plain package, a directory and its .kms.zip, which is
 * what shacl2flink and the platform read. See semforge/package/components.py.
 */

const path = require('path');
const vscode = require('vscode');

const COMPONENT_FILTERS = { 'KMS package': ['zip'] };

/** A .kms.zip or a package directory, chosen in one dialog. */
async function pickSource(title, near) {
  const picked = await vscode.window.showOpenDialog({
    title,
    openLabel: 'Use as component',
    canSelectFiles: true,
    canSelectFolders: true,
    canSelectMany: false,
    filters: COMPONENT_FILTERS,
    defaultUri: near ? vscode.Uri.file(near) : undefined
  });
  return picked && picked[0] ? picked[0].fsPath : undefined;
}

function packageUriOf(node, session) {
  return (node && node.packageUri) || session.uri;
}

/** The report of an update, as a Markdown document beside the editor. */
async function showUpdate(done) {
  const lines = [`# ${done.name}: ${done.old} → ${done.new} (${done.step})`, ''];
  lines.push(done.applied ? 'Replaced.' : '**Not replaced**: this package no longer fits it.', '');
  if (done.version && done.version.length) {
    lines.push(`Package version ${done.version[0]} → ${done.version[1]} ` +
      '(the old one is published).', '');
  }
  const section = (title, items) => {
    lines.push(`## ${title}`, '');
    lines.push(...(items && items.length ? items.map((item) => `- ${item}`) : ['none']));
    lines.push('');
  };
  section('Changes in its shapes', (done.changes || []).map((c) => `\`${c}\``));
  section('Overrides to review', done.stale);
  section('References of this package it no longer declares', done.dangling);
  section('SPARQL rules naming what it no longer declares', done.brokenRules);
  section('Extended entities it no longer has', done.brokenEntities);
  if (done.applied) {
    section('Examples that passed before and fail now', done.regressions);
  }
  const document = await vscode.workspace.openTextDocument(
    { language: 'markdown', content: lines.join('\n') });
  await vscode.window.showTextDocument(document, { preview: true,
    viewColumn: vscode.ViewColumn.Beside });
}

function register(context, clientHolder, session, refreshAll) {
  const request = async (method, params) => {
    if (!clientHolder.client) {
      vscode.window.showErrorMessage('SemForge: the language server is not running.');
      return undefined;
    }
    const done = await clientHolder.client.sendRequest(method, params);
    if (!done || !done.ok) {
      vscode.window.showErrorMessage(`SemForge: ${(done && done.error) || 'failed'}`);
      return undefined;
    }
    return done;
  };

  context.subscriptions.push(
    vscode.commands.registerCommand('semforge.addComponent', async (node) => {
      const uri = packageUriOf(node, session);
      if (!uri) {
        vscode.window.showInformationMessage('SemForge: open or create a package first.');
        return undefined;
      }
      const source = await pickSource('Add a component: a .kms.zip, or a package directory');
      if (!source) {
        return undefined;
      }
      const done = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification,
          title: `SemForge: adding ${path.basename(source)}…` },
        () => request('semforge/addComponent', { uri, source }));
      if (!done) {
        return undefined;
      }
      refreshAll();
      vscode.window.showInformationMessage(
        `SemForge: ${done.name} ${done.version} is a component now, read-only ` +
        `(${done.source}).` + (done.made && done.made.length
          ? ` Created ${done.made.join(', ')} for your own content.` : ''));
      return done;
    }),

    vscode.commands.registerCommand('semforge.updateComponent', async (node) => {
      const uri = packageUriOf(node, session);
      const name = node && node.raw && node.raw.key;
      if (!uri || !name) {
        return undefined;
      }
      const source = await pickSource(`Update ${name}: the new .kms.zip, or its package directory`);
      if (!source) {
        return undefined;
      }
      // A downgrade and another major are taken only when asked for:
      // another major is a new model, switched to deliberately.
      const mode = { downgrade: false, switch: false };
      const run = (force) => vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification,
          title: `SemForge: checking and updating ${name}…` },
        () => request('semforge/updateComponent',
          Object.assign({ uri, name, source, force }, mode)));
      let done = await run(false);
      if (!done) {
        return undefined;
      }
      if (done.unchanged) {
        vscode.window.showInformationMessage(`SemForge: ${name} ${done.new} is already the component.`);
        return done;
      }
      if (done.refused && done.offer) {
        const older = done.offer === 'downgrade';
        const answer = await vscode.window.showWarningMessage(
          older ? `${done.new} is OLDER than ${name} ${done.old}. Downgrade to it?`
            : `${done.new} is another major version of ${name} (${done.old} now): a new model, ` +
              'not an update. Switch to it? Your rules and overrides are checked against it first.',
          { modal: true }, older ? 'Downgrade' : 'Switch major');
        if (!answer) {
          return done;
        }
        mode.downgrade = older;
        mode.switch = !older;
        done = await run(false);
        if (!done) {
          return undefined;
        }
      }
      if (done.refused) {
        vscode.window.showErrorMessage(`SemForge: ${done.refused}. Nothing replaced.`);
        return done;
      }
      if (!done.applied) {
        // Something of this package no longer fits: the report first, then ask.
        await showUpdate(done);
        const answer = await vscode.window.showWarningMessage(
          `${name} ${done.new} breaks part of this package (see the report). Replace it anyway?`,
          { modal: true }, 'Replace anyway');
        if (answer !== 'Replace anyway') {
          return done;
        }
        done = await run(true);
        if (!done) {
          return undefined;
        }
      }
      refreshAll();
      await showUpdate(done);
      return done;
    }),

    vscode.commands.registerCommand('semforge.removeComponent', async (node) => {
      const uri = packageUriOf(node, session);
      const name = node && node.raw && node.raw.key;
      if (!uri || !name) {
        return undefined;
      }
      const answer = await vscode.window.showWarningMessage(
        `Remove the component ${name}?`,
        { modal: true, detail: 'Its archive is deleted from components/. Your own files and ' +
          'its overrides stay; overrides that no longer match fail the check.' },
        'Remove');
      if (answer !== 'Remove') {
        return undefined;
      }
      const done = await request('semforge/removeComponent', { uri, name });
      if (done) {
        refreshAll();
      }
      return done;
    }),

    vscode.commands.registerCommand('semforge.removeOverride', async (node) => {
      const uri = packageUriOf(node, session);
      const index = node && node.raw ? Number(node.raw.key) : NaN;
      if (!uri || Number.isNaN(index)) {
        return undefined;
      }
      const done = await request('semforge/removeOverride', { uri, index });
      if (done) {
        refreshAll();
        vscode.window.showInformationMessage(
          `SemForge: removed the override ${done.override}; the component's constraint applies again.`);
      }
      return done;
    }),

    vscode.commands.registerCommand('semforge.assemblePackage', async (node) => {
      const uri = packageUriOf(node, session);
      const directory = session.directory;
      if (!uri) {
        vscode.window.showInformationMessage('SemForge: open a package first.');
        return undefined;
      }
      const picked = await vscode.window.showOpenDialog({
        title: 'Assemble: where to write the single package (a directory and its .kms.zip)',
        openLabel: 'Assemble here',
        canSelectFiles: false,
        canSelectFolders: true,
        canSelectMany: false,
        defaultUri: directory ? vscode.Uri.file(path.dirname(directory)) : undefined
      });
      if (!picked || !picked[0]) {
        return undefined;
      }
      // shacl2flink and the broker fetch the context the entities name: a new
      // package's published context is usually not served yet.
      const how = await vscode.window.showQuickPick([
        { label: '$(cloud) Entities name the published context',
          description: 'it must be served at its URL', inline: false },
        { label: '$(file-code) Entities carry the context inline',
          description: 'deployable now, before the context is published', inline: true }
      ], { title: 'Assemble: the context of the entities' });
      if (!how) {
        return undefined;
      }
      const done = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: 'SemForge: assembling…' },
        () => request('semforge/assemble',
          { uri, parent: picked[0].fsPath, inlineContext: how.inline }));
      if (!done) {
        return undefined;
      }
      const choice = await vscode.window.showInformationMessage(
        `SemForge: ${done.name} ${done.version} assembled from ${done.components.join(', ')}` +
        (done.overrides.length ? ` with ${done.overrides.length} override(s)` : '') +
        ` → ${path.basename(done.archive)} (${done.digest.slice(0, 19)}…)`,
        'Reveal archive', 'Copy shacl2flink command');
      if (choice === 'Reveal archive') {
        vscode.commands.executeCommand('revealFileInOS', vscode.Uri.file(done.archive));
      } else if (choice === 'Copy shacl2flink command') {
        await vscode.env.clipboard.writeText(`make -C semantic-model/shacl2flink build KMS=${done.folder}`);
      }
      return done;
    })
  );
}

module.exports = { register };
