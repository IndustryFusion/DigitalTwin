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
 * What a package's components contribute, shown read-only.
 *
 * The views show the package COMPOSED -- an entity, a shape, a class with what
 * the components say about it and what the package adds -- because that is
 * what the semantic web means by it. A row the server marks with `origin` (the
 * component it comes from) is the component's: dimmed, so the eye goes to what
 * can be changed, and hidden altogether by "Hide components" when only the
 * package's own additions matter.
 *
 * A tree row cannot be coloured directly; a resource URI of our own scheme can,
 * through a file decoration -- the way VS Code dims an ignored file.
 */

const vscode = require('vscode');

const SCHEME = 'semforge-readonly';
const state = { hidden: false, present: false, packageUri: undefined };
// Made when first needed: modules that only render (typepage.js) are loaded
// without VS Code by the page tests.
let changed;
const emitter = () => changed || (changed = new vscode.EventEmitter());

/** `item` dimmed and explained when its row comes from a component. */
function mark(item, raw, key) {
  if (raw && raw.extended && !raw.origin) {
    const said = `Composed: from the component ${raw.extended}, with what this package adds.`;
    item.tooltip = item.tooltip instanceof vscode.MarkdownString
      ? item.tooltip.appendMarkdown(`\n\n${said}`) : item.tooltip ? `${item.tooltip}\n\n${said}` : said;
    return item;
  }
  if (!raw || !raw.origin) {
    return item;
  }
  item.resourceUri = vscode.Uri.from({ scheme: SCHEME, path: '/' + encodeURIComponent(key || raw.label || '') });
  const said = `Read-only: from the component ${raw.origin}. Add to it; replace a ` +
    'constraint with an override.';
  if (item.tooltip instanceof vscode.MarkdownString) {
    item.tooltip.appendMarkdown(`\n\n${said}`);
  } else {
    item.tooltip = item.tooltip ? `${item.tooltip}\n\n${said}` : said;
  }
  return item;
}

/** Whether a row is shown: everything, unless components are hidden. */
function visible(raw) {
  return !(state.hidden && raw && raw.origin);
}

/** Whether any row, at any depth, comes from a component. */
function fromComponents(rows) {
  return (rows || []).some((raw) => raw && (raw.origin || raw.extended ||
    fromComponents(raw.children)));
}

/**
 * Say whether the package shown has components (it decides the toggle). Kept
 * per package: another package starts over, with its components shown.
 */
function seen(rows, packageUri) {
  if (packageUri !== state.packageUri) {
    state.packageUri = packageUri;
    if (state.hidden) {
      state.hidden = false;
      vscode.commands.executeCommand('setContext', 'semforge.hideComponents', false);
    }
    if (state.present) {
      state.present = false;
      vscode.commands.executeCommand('setContext', 'semforge.hasComponents', false);
    }
  }
  if (!state.present && fromComponents(rows)) {
    state.present = true;
    vscode.commands.executeCommand('setContext', 'semforge.hasComponents', true);
  }
}

function register(context, refreshAll) {
  const toggle = async (hidden) => {
    state.hidden = hidden;
    await vscode.commands.executeCommand('setContext', 'semforge.hideComponents', hidden);
    emitter().fire(hidden);
    refreshAll();
  };
  context.subscriptions.push(
    vscode.window.registerFileDecorationProvider({
      provideFileDecoration(uri) {
        if (uri.scheme !== SCHEME) {
          return undefined;
        }
        return new vscode.FileDecoration(undefined, 'read-only, from a component',
          new vscode.ThemeColor('disabledForeground'));
      }
    }),
    vscode.commands.registerCommand('semforge.hideComponents', () => toggle(true)),
    vscode.commands.registerCommand('semforge.showComponents', () => toggle(false)),
    emitter()
  );
}

module.exports = { register, mark, visible, seen, onDidChange: (listener) => emitter().event(listener), state };
