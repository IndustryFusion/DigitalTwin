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
 * Switched-off shapes on a page (semforge-sdk/switched-off-shapes): what
 * switched a row off, in words, its badge and the classes of its rows. No VS
 * Code here: the pages rendered with it are loaded without VS Code by the page
 * tests. The trees and the commands are in switchedoff.js.
 */

function basename(location) {
  const text = String(location || '');
  const file = text.replace(/:\d+$/, '');
  return file.split(/[\\/]/).pop() || text;
}

/** What switched it off, in words. */
function describe(mark) {
  if (!mark) {
    return '';
  }
  if (mark.by === 'override') {
    return `by the override ${mark.text} in kms.yaml` + (mark.reason ? ` (${mark.reason})` : '');
  }
  if (mark.component) {
    return `by the component ${mark.component} itself (${basename(mark.definedAt)}); ` +
      'a component is read-only';
  }
  return `by sh:deactivated true in ${basename(mark.definedAt)}`;
}

function escape(value) {
  return String(value === undefined || value === null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/** A page action of a scope: `showSwitchedOff`, or `ruleShowSwitchedOff` for 'rule'. */
function action(scope, name) {
  return scope ? scope + name[0].toUpperCase() + name.slice(1) : name;
}

/**
 * The badge of a page row, '' when it is not switched off. `at` is what the
 * page's click script posts back with the action (data-row, data-contrib);
 * `scope` tells the page which of its lists the row is in: '' (attributes),
 * 'rule', 'check' or 'page'. `always` shows it on a row within one: a rule row
 * of a switched-off shape stands for the shape's check.
 */
function badge(mark, at, scope, always) {
  if (!mark || !(mark.here || always)) {
    return '';
  }
  const data = at || '';
  return `<span class="switched-off" title="${escape(`Switched off ${describe(mark)}. ` +
    'Validation and the platform skip it.')}">⊘ switched off · ` +
    `<a tabindex="0" role="link" class="act" data-action="${action(scope, 'showSwitchedOff')}" ` +
    `${data}>${mark.by === 'override' ? 'override' : 'where'}</a>` +
    (mark.canSwitchOn ? ` · <a tabindex="0" role="link" class="act" ` +
      `data-action="${action(scope, 'switchOn')}" ${data}>switch on</a>` : '') + '</span>';
}

/** The class of a page row: `off` within a switched-off shape, `off-here` on it. */
function rowClass(mark) {
  return !mark ? '' : mark.here ? 'off-here' : 'off';
}

const CSS = `
.switched-off { display: inline-block; margin-left: .5em; padding: 0 .4em; border-radius: 3px;
  font-size: .85em; color: var(--vscode-editorWarning-foreground);
  border: 1px solid var(--vscode-editorWarning-foreground); white-space: nowrap; }
.off, tr.off td { opacity: .55; }
`;

const SCOPES = ['', 'rule', 'check', 'page'];

module.exports = { basename, describe, escape, action, badge, rowClass, CSS, SCOPES };
