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

'use strict';

// Remove with subtree… from a page's row menu, on a reference written in a
// form other than "type": "Relationship", "object": "<iri>" (#1218): the
// prefixed type and the object as {"@id": …}. A click from an older page,
// whose row no longer matches, removes nothing.

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vscode = require('vscode');
const { WORKSPACE, PACKAGE_URI, semforge, until, answering } = require('./helpers');

const CUTTER = 'urn:plasmacutter:1';
const FILTER = 'iffBaseEntities:hasFilter';
const LABEL = '$(trash) Remove what hasFilter points at, with its subtree…';

describe('Remove with subtree… on a reference row of a page', () => {
  it('takes a non-plain form, and only the row the page showed', async function () {
    this.timeout(120000);
    const api = await semforge();
    const pages = api.pages.case;
    const model = path.join(WORKSPACE, 'model-instance.jsonld');
    const saved = fs.readFileSync(model, 'utf-8');
    try {
      const documents = JSON.parse(saved);
      documents.find((d) => d.id === CUTTER)[FILTER] =
        { type: 'ngsi-ld:Relationship', object: { '@id': 'urn:filter:2' } };
      fs.writeFileSync(model, JSON.stringify(documents, null, 2));
      await vscode.commands.executeCommand('workbench.action.closeAllEditors');
      await vscode.commands.executeCommand('semforge.openModelPage', { packageUri: PACKAGE_URI });
      const where = () => {
        const page = pages.main.page;
        const file = page && page.kind === 'model' ? page.files.findIndex((f) => f.path === model) : -1;
        const card = file >= 0 ? page.files[file].cards.findIndex((c) => c.id === CUTTER) : -1;
        const row = card >= 0 ? page.files[file].cards[card].attributes.findIndex((a) => a.term === FILTER &&
          a.target === 'urn:filter:2') : -1;
        return row >= 0 && { file, card, row, shown: page.files[file].cards[card] };
      };
      const at = await until(where, 'the reference row on the Main page');
      const shown = { digest: at.shown.digest, file: at.shown.file, position: at.shown.position, id: CUTTER,
        target: 'urn:filter:2' };
      const address = `${at.file}.${at.card}.${at.row}`;

      // From an older page: its row pointed elsewhere. Nothing is removed.
      let session = answering([{ kind: 'pick', label: LABEL }]);
      try {
        await pages.main.receive({ command: 'rowMenu', at: address,
          value: Object.assign({}, shown, { target: 'urn:filter:1' }) });
      } finally {
        session.restore();
      }
      assert.deepStrictEqual(session.asked.map((a) => a.kind), ['pick'], 'no removal was asked for');
      assert.ok(JSON.parse(fs.readFileSync(model, 'utf-8')).some((d) => d.id === 'urn:filter:2'),
        'the older page removed nothing');

      // The row the page shows.
      const again = await until(where, 'the reference row after the refusal');
      session = answering([{ kind: 'pick', label: LABEL }, { kind: 'warning', button: 'Remove' }]);
      try {
        await pages.main.receive({ command: 'rowMenu', at: `${again.file}.${again.card}.${again.row}`,
          value: Object.assign({}, shown, { digest: again.shown.digest }) });
      } finally {
        session.restore();
      }
      assert.ok(session.asked[1].offered.message.startsWith('Remove urn:filter:2 with its subtree'),
        session.asked[1].offered.message);
      const ids = JSON.parse(fs.readFileSync(model, 'utf-8')).map((d) => d.id);
      assert.ok(!ids.includes('urn:filter:2'), 'the entity it pointed at is gone');
      assert.ok(ids.includes(CUTTER), 'the cutter stays');
    } finally {
      fs.writeFileSync(model, saved);
      await vscode.commands.executeCommand('workbench.action.closeAllEditors');
    }
  });
});
