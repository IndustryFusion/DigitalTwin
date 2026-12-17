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
'use strict';

const NotDeliveredError = require('./notDelivered.js');

// Classes of Postgres error codes that say that a row itself is the cause:
// a feature the table doesn't support for it, its cardinality, its data, a
// constraint, a limit. Everything else says something about the database: not
// reachable, starting, read-only, full, a deadlock, a missing table. An error
// without such a code is no refusal either.
const REFUSED_ROW = ['0A', '21', '22', '23', '54'];

const isRefusal = function (err) {
  const code = err.original && err.original.code;
  return (typeof code === 'string' && code.length === 5 && REFUSED_ROW.includes(code.slice(0, 2))) ||
    err.name === 'SequelizeValidationError' || err.name === 'AggregateError';
};

/**
 * Writes rows to a table of the history, many with one statement, with the
 * result that single upserts in their order would have: the last value of a
 * key wins, and a column that a row doesn't name, or names without a value,
 * stays as it is.
 *
 * @param {object} logger - winston-style logger
 */
module.exports = function HistoryWriter (logger) {
  const keyOf = (table, row) => JSON.stringify(table.primaryKeyAttributes.map(name => row[name]));
  const columnsOf = row => Object.keys(row).sort().join();

  // The statements for the rows, each a list of rows with the same columns and
  // different keys, as one statement needs them. Of the rows of a key with the
  // same columns only the last one counts; a row of that key with other columns
  // goes into a later statement, so that the order of the two is kept.
  const statements = function (table, rows) {
    const rounds = [];
    const last = new Map();
    rows.forEach(function (row) {
      const key = keyOf(table, row);
      const columns = columnsOf(row);
      const before = last.get(key);
      let round = 0;
      if (before !== undefined) {
        round = before.columns === columns ? before.round : before.round + 1;
      }
      last.set(key, { round, columns });
      rounds[round] = rounds[round] || new Map();
      if (!rounds[round].has(columns)) {
        rounds[round].set(columns, new Map());
      }
      rounds[round].get(columns).set(key, row);
    });
    return rounds.flatMap(round => [...round.values()].map(byKey => [...byKey.values()]));
  };

  const notWritten = err => new NotDeliveredError('could not write to the database', err);

  const named = row => Object.fromEntries(Object.entries(row).filter(([, value]) => value !== undefined));

  // The rows as they came, not merged: a refused row takes no good one of the
  // same key with it.
  const writeOneByOne = async function (table, rows) {
    for (const row of rows) {
      try {
        await table.upsert(row);
      } catch (err) {
        if (!isRefusal(err)) {
          throw notWritten(err);
        }
        logger.error(`The database refuses a row, dropped: ${err.message}: ${JSON.stringify(row)}`);
      }
    }
  };

  /** @throws NotDeliveredError when the rows are not all written or refused */
  this.write = async function (table, rows) {
    rows = rows.map(named);
    for (const group of statements(table, rows)) {
      const changing = Object.keys(group[0]).filter(name => !table.primaryKeyAttributes.includes(name));
      try {
        await table.bulkCreate(group, { updateOnDuplicate: changing, returning: false });
      } catch (err) {
        if (!isRefusal(err)) {
          throw notWritten(err);
        }
        logger.debug(`Refused as a whole, so one by one: ${err.message}`);
        await writeOneByOne(table, rows);
        return;
      }
    }
  };
};
