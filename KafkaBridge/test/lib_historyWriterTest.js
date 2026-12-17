/**
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
/* global describe it beforeEach */
'use strict';

const { assert } = require('chai');
const HistoryWriter = require('../lib/historyWriter.js');
const NotDeliveredError = require('../lib/notDelivered.js');

const PK = ['id', 'observedAt', 'datasetId'];

// A table as the bridge uses it: rows by primary key, and a database that can
// be away or refuse a row, with the errors of sequelize and Postgres.
const fakeTable = function () {
  const table = {
    primaryKeyAttributes: PK,
    rows: new Map(),
    statements: 0,
    away: null,
    refuses: () => null
  };
  const store = function (rows, fields) {
    table.statements++;
    if (table.away) { throw table.away; }
    const keys = rows.map(row => PK.map(k => row[k]).join('|'));
    if (new Set(keys).size !== keys.length) {
      throw Object.assign(new Error('ON CONFLICT DO UPDATE command cannot affect row a second time'), { original: { code: '21000' } });
    }
    const refused = rows.map(table.refuses).find(e => e);
    if (refused) { throw refused; }
    rows.forEach((row, i) => {
      const changed = Object.fromEntries(Object.entries(row).filter(([k]) => fields === undefined || fields.includes(k) || PK.includes(k)));
      table.rows.set(keys[i], Object.assign(table.rows.get(keys[i]) || {}, changed));
    });
  };
  table.bulkCreate = async (rows, options) => store(rows, options.updateOnDuplicate);
  table.upsert = async row => store([row]);
  return table;
};

const refusal = (code, message) => Object.assign(new Error(message), { name: 'SequelizeDatabaseError', original: { code } });
const row = (id, value, more) => Object.assign({ id, observedAt: 't1', datasetId: '@none', value }, more);

describe('Test the writer of the history', function () {
  let table;
  let logged;
  let writer;
  beforeEach(function () {
    table = fakeTable();
    logged = [];
    writer = new HistoryWriter({ debug: () => {}, error: line => logged.push(line) });
  });

  it('Should write many rows with one statement', async function () {
    await writer.write(table, Array.from({ length: 300 }, (_, i) => row('a' + i, i)));
    assert.equal(table.rows.size, 300);
    assert.equal(table.statements, 1);
  });

  it('Should write nothing for no rows', async function () {
    await writer.write(table, []);
    assert.equal(table.statements, 0);
  });

  it('Should keep the last value of a key that comes twice', async function () {
    await writer.write(table, [row('a', 1), row('b', 1), row('a', 2), row('a', 3)]);
    assert.equal(table.rows.get('a|t1|@none').value, 3);
    assert.equal(table.rows.size, 2);
  });

  it('Should leave what a later record does not name as the earlier one set it, as single writes do', async function () {
    await writer.write(table, [row('a', 1, { unitCode: 'MTR' }), row('a', 2), row('b', 1)]);
    assert.include(table.rows.get('a|t1|@none'), { value: 2, unitCode: 'MTR' });
    await writer.write(table, [row('a', 3), row('c', 1, { lang: 'en' })]);
    assert.include(table.rows.get('a|t1|@none'), { value: 3, unitCode: 'MTR' });
  });

  it('Should not empty a column that a later record has without a value, as single writes do', async function () {
    await writer.write(table, [row('a', 1), row('a', undefined)]);
    assert.equal(table.rows.get('a|t1|@none').value, 1);
    await writer.write(table, [row('a', undefined)]);
    assert.equal(table.rows.get('a|t1|@none').value, 1);
  });

  it('Should keep a good row when a refused one has the same key', async function () {
    table.refuses = r => (r.value === 'bad' ? refusal('22021', 'invalid byte sequence') : null);
    await writer.write(table, [row('a', 1), row('b', 1), row('a', 'bad'), row('b', 2)]);
    assert.equal(table.rows.get('a|t1|@none').value, 1);
    assert.equal(table.rows.get('b|t1|@none').value, 2);
    assert.equal(logged.length, 1);
  });

  it('Should take nothing over from a refused row into a good one of the same key', async function () {
    table.refuses = r => (r.nodeType === undefined ? refusal('23502', 'null value in column "nodeType"') : null);
    await writer.write(table, [row('a', 1, { parentId: 'p' }), row('a', 2, { nodeType: '@value' })]);
    assert.deepEqual(table.rows.get('a|t1|@none'), row('a', 2, { nodeType: '@value' }));
    assert.equal(logged.length, 1);
  });

  it('Should write rows of one key with different columns in their order', async function () {
    await writer.write(table, [row('a', 1, { lang: 'en' }), row('a', 2), row('a', 3, { lang: 'de' }), row('a', 4)]);
    assert.include(table.rows.get('a|t1|@none'), { value: 4, lang: 'de' });
  });

  it('Should drop only the row that the database refuses', async function () {
    table.refuses = r => (r.id === 'bad' ? refusal('23502', 'null value in column "nodeType"') : null);
    await writer.write(table, [row('a', 1), row('bad', 1), row('b', 1)]);
    assert.deepEqual([...table.rows.keys()], ['a|t1|@none', 'b|t1|@none']);
    assert.equal(logged.length, 1);
    assert.include(logged[0], 'bad');
    assert.include(logged[0], 'nodeType');
  });

  // Sequelize can't put an object into a TEXT column and says so with a plain
  // Error, before anything is sent: the row's fault, not the database's (#1509).
  it('Should drop a row whose value Sequelize cannot put into a statement, and write the rows around it', async function () {
    table.refuses = r => (typeof r.value === 'object' ? new Error('Invalid value { a: 1 }') : null);
    await writer.write(table, [row('a', 1), row('json', { a: 1 }), row('b', 1)]);
    assert.deepEqual([...table.rows.keys()], ['a|t1|@none', 'b|t1|@none']);
    assert.equal(logged.length, 1);
    assert.include(logged[0], 'Invalid value');
  });

  it('Should not count rows as written when the database is not there or not ready', async function () {
    const errors = [
      // raised by Sequelize before a statement is sent, without a Postgres code
      Object.assign(new Error('connect ETIMEDOUT'), { name: 'SequelizeConnectionError' }),
      Object.assign(new Error('getaddrinfo ENOTFOUND acid-cluster'), { name: 'SequelizeHostNotFoundError' }),
      Object.assign(new Error('Query timed out'), { name: 'SequelizeTimeoutError' }),
      Object.assign(new Error('write EPIPE'), { code: 'EPIPE' }),
      Object.assign(new Error('read ECONNRESET'), { name: 'SequelizeDatabaseError', original: { code: 'ECONNRESET' } }),
      refusal('08006', 'connection failure'),
      refusal('28P01', 'password authentication failed for user "ngb"'),
      Object.assign(new Error('connect ECONNREFUSED'), { name: 'SequelizeConnectionRefusedError' }),
      Object.assign(new Error('Operation timeout'), { name: 'SequelizeConnectionAcquireTimeoutError' }),
      new Error('Connection terminated unexpectedly'),
      refusal('57P03', 'the database system is starting up'),
      refusal('57P01', 'terminating connection due to administrator command'),
      refusal('25006', 'cannot execute INSERT in a read-only transaction'),
      refusal('53100', 'could not extend file: No space left on device'),
      refusal('40P01', 'deadlock detected'),
      refusal('42P01', 'relation "attributes" does not exist')
    ];
    for (const error of errors) {
      table.away = error;
      try {
        await writer.write(table, [row('a', 1), row('b', 1)]);
      } catch (err) {
        assert.instanceOf(err, NotDeliveredError, error.message);
        assert.include(err.message, error.message);
        continue;
      }
      assert.fail('counted as written: ' + error.message);
    }
    table.away = null;
    await writer.write(table, [row('a', 1), row('b', 1)]);
    assert.equal(table.rows.size, 2);
  });

  it('Should not drop a row when the database goes away while the rows are written one by one', async function () {
    table.refuses = r => {
      if (r.id !== 'bad') { return null; }
      table.away = new Error('Connection terminated unexpectedly');
      return refusal('22021', 'invalid byte sequence');
    };
    try {
      await writer.write(table, [row('bad', 1), row('a', 1)]);
    } catch (err) {
      assert.instanceOf(err, NotDeliveredError);
      return;
    }
    assert.fail('the row a is lost');
  });
});
