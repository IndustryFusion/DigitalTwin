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

// A shape that goes on in a second statement, as the getting-started guide
// extends one (#1476), in a real VS Code: the page shows the attributes of
// both statements, an edit lands in the statement its attribute stands in, and
// an attribute constrained in both is refused with both lines named.

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vscode = require('vscode');
const { WORKSPACE, PACKAGE_URI, semforge, until, answering, read } = require('./helpers');

const ENT = 'https://industryfusion.github.io/contexts/example/v0/base_entities/';
const STATEMENT = (attribute) => `
iffBaseShacl:WorkpieceShape sh:property [ sh:path iffBaseEntities:${attribute} ;
        sh:minCount 0 ;
        sh:maxCount 1 ;
        sh:nodeKind sh:BlankNode ;
        sh:property [ sh:path ngsild:hasValue ; sh:maxInclusive 10.0 ] ] .
`;

/** The Workpiece page once `ready` holds of its row `label`. */
async function workpiece(api, label, ready = () => true) {
  return until(async () => {
    await vscode.commands.executeCommand('semforge.openTypePage',
      { raw: { kind: 'type', targetClass: `${ENT}Workpiece`, label: 'Workpiece', children: [] },
        packageUri: PACKAGE_URI });
    const page = api.pages.type.page;
    return page && page.label === 'Workpiece' &&
      page.attributes.some((a) => a.label === label && ready(a)) && page;
  }, `the Workpiece page with ${label}`);
}

/** Presence, Between… 2 and 3 on the first row of `label`; the errors shown. */
async function between(api, page, label, ...first) {
  const row = page.attributes.findIndex((a) => a.label === label);
  const session = answering([...first, { kind: 'pick', label: 'Between…' },
    { kind: 'input', value: '2' }, { kind: 'input', value: '3' }]);
  const errors = [];
  const showError = vscode.window.showErrorMessage;
  vscode.window.showErrorMessage = async (message) => { errors.push(message); };
  try {
    await api.pages.type.receive({ command: 'presence', row });
  } finally {
    session.restore();
    vscode.window.showErrorMessage = showError;
  }
  return errors;
}

function write(name, text) {
  fs.writeFileSync(path.join(WORKSPACE, name), text);
}

describe('A shape written in two statements', () => {
  it('shows both, and edits each attribute where it stands', async () => {
    const api = await semforge();
    const original = read('shacl.ttl');
    write('knowledge.ttl', `${read('knowledge.ttl')}
iffBaseEntities:hasLoad a owl:DatatypeProperty ;
    rdfs:domain iffBaseEntities:Workpiece ;
    rdfs:range <https://uri.etsi.org/ngsi-ld/Property> .
`);
    write('shacl.ttl', original + STATEMENT('hasLoad'));

    let page = await workpiece(api, 'hasLoad');
    assert.ok(page.attributes.some((a) => a.label === 'hasHeight'), 'the first statement is shown too');
    assert.deepStrictEqual(await between(api, page, 'hasHeight'), []);
    await until(() => /sh:minCount 2/.test(read('shacl.ttl').slice(0, original.length)),
      'the edit in the first statement');
    assert.ok(read('shacl.ttl').endsWith(STATEMENT('hasLoad')), 'the second statement is as it was');

    const first = read('shacl.ttl').slice(0, -STATEMENT('hasLoad').length);
    page = await workpiece(api, 'hasLoad');
    assert.deepStrictEqual(await between(api, page, 'hasLoad'), []);
    await until(() => /hasLoad[\s\S]*sh:minCount 2[\s\S]*sh:maxCount 3/.test(
      read('shacl.ttl').slice(first.length)), 'the edit in the second statement');
    assert.ok(read('shacl.ttl').startsWith(first), 'the first statement is as it was');
    write('shacl.ttl', original);
  });

  it('refuses an attribute that stands in both, naming both lines', async () => {
    const api = await semforge();
    const twice = read('shacl.ttl') + STATEMENT('hasHeight');
    write('shacl.ttl', twice);
    // One row with what holds in all; both places beneath it, each with its own bound.
    const page = await workpiece(api, 'hasHeight', (a) => (a.contributions || []).length === 2);
    const row = page.attributes.find((a) => a.label === 'hasHeight');
    assert.deepStrictEqual(row.contributions.map((c) => c.value), ['0 – 5', '≤ 10']);
    const errors = await between(api, page, 'hasHeight',
      { kind: 'pick', choose: (items) => items[0] });
    assert.strictEqual(errors.length, 1, JSON.stringify(errors));
    assert.match(errors[0], /constrained in 2 places in WorkpieceShape: shacl\.ttl:\d+, shacl\.ttl:\d+/);
    assert.strictEqual(read('shacl.ttl'), twice, 'nothing was written');
    await vscode.commands.executeCommand('workbench.action.closeAllEditors');
  });
});
