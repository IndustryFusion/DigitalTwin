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
 * Switched-off shapes (semforge-sdk/switched-off-shapes).
 *
 * A node shape, property shape, SPARQL constraint or rule that says
 * `sh:deactivated true` is skipped by validation and by the platform. The
 * server marks its rows with `switchedOff`: `here` on the row that is switched
 * off itself, without it on every row within; `by` an override in kms.yaml or
 * a statement in a shapes file; `canSwitchOn` unless a component's own file
 * says it.
 *
 * In a tree, the switched-off row says so in its description and carries one
 * row beneath it, "switched off", that opens what switched it off and offers
 * Switch on. Rows within are dimmed. On a page, a "switched off" badge links
 * to it and offers Switch on.
 */

const vscode = require('vscode');
const { action, basename, badge, describe, rowClass, CSS, SCOPES } = require('./switchedoffhtml');

const SCHEME = 'semforge-switchedoff';
const MARKER = 'switchedOffMarker';

/** The marker row beneath a switched-off row, as a raw row of the tree. */
function markerRow(raw) {
  const mark = raw.switchedOff;
  return { kind: MARKER, label: 'switched off', detail: describe(mark), switchedOff: mark,
    shape: mark.shape, children: [] };
}

/** Each row that is switched off itself gets its marker row first. */
function withMarkers(rows) {
  for (const raw of rows || []) {
    if (!raw || raw.kind === MARKER) {
      continue;
    }
    withMarkers(raw.children);
    if (raw.switchedOff && raw.switchedOff.here &&
        !(raw.children || []).some((child) => child && child.kind === MARKER)) {
      raw.children = [markerRow(raw)].concat(raw.children || []);
    }
  }
  return rows;
}

function isMarker(raw) {
  return Boolean(raw && raw.kind === MARKER);
}

/** A tree item for the marker row. */
function markerItem(raw, packageUri) {
  const item = new vscode.TreeItem(raw.label, vscode.TreeItemCollapsibleState.None);
  const mark = raw.switchedOff;
  item.description = raw.detail;
  item.iconPath = new vscode.ThemeIcon('circle-slash', new vscode.ThemeColor('list.warningForeground'));
  item.contextValue = mark.canSwitchOn ? 'switchedOffCanSwitchOn' : 'switchedOff';
  item.tooltip = `Switched off ${raw.detail}. Validation and the platform skip it.` +
    (mark.canSwitchOn ? '\n\nRight-click: Switch on.' : '');
  item.command = { command: 'semforge.showSwitchedOff', title: 'Show what switched it off',
    arguments: [{ raw, packageUri }] };
  return item;
}

/** `item` said to be switched off, or dimmed within one. */
function decorate(item, raw, key) {
  const mark = raw && raw.switchedOff;
  if (!mark || isMarker(raw)) {
    return item;
  }
  const said = mark.here ? `Switched off ${describe(mark)}.` : `Within what is switched off ${describe(mark)}.`;
  if (item.tooltip && typeof item.tooltip.appendMarkdown === 'function') {
    item.tooltip.appendMarkdown(`\n\n${said}`);
  } else {
    item.tooltip = item.tooltip ? `${item.tooltip}\n\n${said}` : said;
  }
  if (mark.here) {
    item.description = `switched off${item.description ? ` · ${item.description}` : ''}`;
    if (item.collapsibleState === vscode.TreeItemCollapsibleState.None) {
      item.collapsibleState = vscode.TreeItemCollapsibleState.Collapsed;
    }
  }
  if (!item.resourceUri) {
    item.resourceUri = vscode.Uri.from({ scheme: SCHEME, path: '/' +
      encodeURIComponent(`${mark.here ? 'here' : 'within'}/${key || raw.label || ''}`) });
  }
  return item;
}

// -- pages ----------------------------------------------------------------------

const PAGE_ACTIONS = {};
for (const scope of SCOPES) {
  PAGE_ACTIONS[action(scope, 'showSwitchedOff')] = { scope, command: 'semforge.showSwitchedOff' };
  PAGE_ACTIONS[action(scope, 'switchOn')] = { scope, command: 'semforge.switchOn' };
}

/**
 * A page's message for a badge, handled: `markFor(scope, message)` finds the
 * mark of the row it names. Returns false for any other message.
 */
async function pageAction(message, packageUri, markFor) {
  const found = PAGE_ACTIONS[message && message.command];
  if (!found) {
    return false;
  }
  const mark = markFor(found.scope, message);
  if (mark) {
    await vscode.commands.executeCommand(found.command, { packageUri, mark });
  }
  return true;
}

// -- the commands ---------------------------------------------------------------

/** The mark a command was given: a tree node, or a page's {packageUri, mark}. */
function markOf(argument) {
  if (!argument) {
    return undefined;
  }
  if (argument.mark) {
    return argument.mark;
  }
  return argument.raw && argument.raw.switchedOff;
}

function packageOf(argument, session) {
  return (argument && argument.packageUri) || (session && session.uri);
}

async function show(argument) {
  const mark = markOf(argument);
  if (!mark || !mark.definedAt) {
    return false;
  }
  await require('./reveal').showLocation(mark.definedAt, true);
  return true;
}

/** Switch on, after saying what it changes. Returns the server's answer, or undefined. */
async function switchOn(clientHolder, argument, packageUri, ask = true) {
  const mark = markOf(argument);
  if (!mark || !mark.canSwitchOn || !packageUri) {
    if (mark && !mark.canSwitchOn) {
      vscode.window.showInformationMessage(`SemForge: it is switched off ${describe(mark)}; ` +
        'there is nothing here to switch on.');
    }
    return undefined;
  }
  if (ask) {
    const what = mark.by === 'override'
      ? `The override ${mark.text} is removed from kms.yaml.`
      : `sh:deactivated true is removed from ${basename(mark.definedAt)}.`;
    const answer = await vscode.window.showWarningMessage('Switch it on?',
      { modal: true, detail: `${what} Validation, and the platform once the package is ` +
        'deployed, check it again.' }, 'Switch on');
    if (answer !== 'Switch on') {
      return undefined;
    }
  }
  if (!clientHolder.client) {
    vscode.window.showErrorMessage('SemForge: the language server is not running.');
    return undefined;
  }
  const params = { uri: packageUri, shape: mark.shape, path: mark.path || [] };
  if (mark.by === 'override') {
    params.override = mark.override;
  }
  if (mark.query) {
    params.query = mark.query;
  }
  const done = await clientHolder.client.sendRequest('semforge/switchOn', params);
  if (!done || !done.ok) {
    vscode.window.showErrorMessage(`SemForge: ${(done && done.error) || 'failed'}`);
    return undefined;
  }
  vscode.window.showInformationMessage(`SemForge: switched on (${done.switchedOn}).`);
  return done;
}

function register(context, clientHolder, session, refreshAll, pages) {
  const refreshPages = () => {
    for (const page of Object.values(pages || {})) {
      if (page && page.panel && !page.panel.visible && typeof page.flushRefresh === 'function') {
        // Behind kms.yaml, say, after following the link: drawn again when shown.
        page.staleWhileHidden = true;
      } else if (page && typeof page.refresh === 'function') {
        page.refresh();
      }
    }
  };
  context.subscriptions.push(
    vscode.window.registerFileDecorationProvider({
      provideFileDecoration(uri) {
        if (uri.scheme !== SCHEME) {
          return undefined;
        }
        return uri.path.startsWith('/here')
          ? new vscode.FileDecoration('⊘', 'switched off', new vscode.ThemeColor('list.warningForeground'))
          : new vscode.FileDecoration(undefined, 'within what is switched off',
            new vscode.ThemeColor('disabledForeground'));
      }
    }),
    vscode.commands.registerCommand('semforge.showSwitchedOff', (argument) => show(argument)),
    vscode.commands.registerCommand('semforge.switchOn', async (argument, options) => {
      const done = await switchOn(clientHolder, argument, packageOf(argument, session),
        !(options && options.confirmed));
      if (done) {
        refreshAll();
        refreshPages();
      }
      return done;
    })
  );
}

module.exports = { register, describe, markerRow, withMarkers, isMarker, markerItem, decorate,
  badge, rowClass, pageAction, CSS, MARKER, switchOn, show };
