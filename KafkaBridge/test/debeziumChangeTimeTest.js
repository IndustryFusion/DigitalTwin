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
/* global describe it */
'use strict';

// The Debezium bridge stamps a deletion, and a value without a time of its
// own, with the time of the change in the database (#1513). A bridge that read
// the changes late stamped them with that moment instead, so an old deletion
// won over the re-creation after it.

const { assert } = require('chai');
const rewire = require('rewire');

const NGSILD = 'https://uri.etsi.org/ngsi-ld/';
const ID = 'urn:x:1';
const T0 = Date.parse('2026-12-18T08:00:00Z');
const DELETED_AT = T0 + 60000;
const CREATED_AGAIN_AT = T0 + 120000;
// the bridge reads all of it 20 minutes later
const LATE = T0 + 20 * 60000;

const time = millis => [{ '@type': NGSILD + 'DateTime', '@value': new Date(millis).toISOString() }];

// row <value> <times>: the entity as Scorpio stores it, with an attribute of
// each kind: with observedAt, with modifiedAt only, and with neither
const row = function (value, { observedAt, modifiedAt }) {
  const property = extra => [Object.assign({ '@type': [NGSILD + 'Property'], [NGSILD + 'hasValue']: [{ '@value': value }] }, extra)];
  return {
    id: ID,
    e_types: ['https://example.com/T'],
    entity: JSON.stringify({
      '@id': ID,
      '@type': ['https://example.com/T'],
      'https://example.com/observed': property({ [NGSILD + 'observedAt']: time(observedAt) }),
      'https://example.com/modified': property({ [NGSILD + 'modifiedAt']: time(modifiedAt) }),
      'https://example.com/plain': property({})
    })
  };
};

const record = (before, after, tsMs) => JSON.stringify(Object.assign({ before, after, op: after ? (before ? 'u' : 'c') : 'd' },
  tsMs ? { source: { ts_ms: tsMs } } : {}));

// What the bridge sends to the attributes topic for these records, read late
const attributesOf = async function (records) {
  const app = rewire('../debeziumBridge/app.js');
  const sent = [];
  let eachMessage;
  let subscription;
  app.__set__({
    consumer: { connect: async () => {}, subscribe: async s => { subscription = s; }, run: async o => { eachMessage = o.eachMessage; } },
    producer: { connect: async () => {}, sendBatch: async ({ topicMessages }) => topicMessages.forEach(t => sent.push(...t.messages.map(m => ({ topic: t.topic, value: JSON.parse(m.value) })))) },
    KafkaHealth: function () { return { start: () => {}, shutdown: () => {} }; },
    process: { on: () => {}, once: () => {} },
    logger: { info: () => {}, debug: () => {}, warn: () => {}, error: () => {} },
    nowMillis: () => LATE
  });
  await app.__get__('startListener')();
  for (const [i, value] of records.entries()) {
    await eachMessage({ topic: 't', partition: 0, message: { value, timestamp: String(LATE), offset: String(i) } });
  }
  const config = app.__get__('config');
  return { subscription, attributes: sent.filter(m => m.topic === config.debeziumBridge.attributesTopic).map(m => m.value) };
};

// last <attributes> <name>: what the validation and the history keep of an
// attribute: the newest observedAt, of equal ones the later record
const last = function (attributes, name) {
  const all = attributes.filter(a => a.name === name);
  return all.reduce((kept, a) => (kept === undefined || a.observedAt >= kept.observedAt ? a : kept), undefined);
};

describe('Test the time the Debezium bridge stamps on a change', function () {
  const created = row(1, { observedAt: T0, modifiedAt: T0 });
  const createdAgain = row(5, { observedAt: CREATED_AGAIN_AT, modifiedAt: CREATED_AGAIN_AT });

  it('Should keep an entity deleted and created again while the bridge was behind, for every kind of attribute', async function () {
    const { attributes } = await attributesOf([
      record(null, created, T0),
      record(created, null, DELETED_AT),
      record(null, createdAgain, CREATED_AGAIN_AT)
    ]);
    for (const name of ['https://example.com/observed', 'https://example.com/modified', 'https://example.com/plain']) {
      const kept = last(attributes, name);
      assert.isNotTrue(kept.deleted, `${name} counts as deleted`);
      assert.equal(kept.attributeValue, 5, name);
    }
  });

  it('Should stamp a deletion with the time it was made', async function () {
    const { attributes } = await attributesOf([record(null, created, T0), record(created, null, DELETED_AT)]);
    const deletions = attributes.filter(a => a.deleted);
    assert.lengthOf(deletions, 3);
    deletions.forEach(d => assert.equal(d.observedAt, '2026-12-18 08:01:00.000'));
  });

  it('Should stamp a value without observedAt with its modifiedAt, and one with neither with the time of the change', async function () {
    const { attributes } = await attributesOf([record(null, created, T0 + 5)]);
    assert.equal(last(attributes, 'https://example.com/observed').observedAt, '2026-12-18 08:00:00.000');
    assert.equal(last(attributes, 'https://example.com/modified').observedAt, '2026-12-18 08:00:00.000');
    assert.equal(last(attributes, 'https://example.com/plain').observedAt, '2026-12-18 08:00:00.005');
  });

  it('Should keep an attribute deleted when the value that follows was observed before the deletion, as before', async function () {
    const old = row(5, { observedAt: T0 + 1000, modifiedAt: CREATED_AGAIN_AT });
    const { attributes } = await attributesOf([record(null, created, T0), record(created, null, DELETED_AT), record(null, old, CREATED_AGAIN_AT)]);
    assert.isTrue(last(attributes, 'https://example.com/observed').deleted);
    assert.isNotTrue(last(attributes, 'https://example.com/modified').deleted);
  });

  it('Should take the time of processing for a record without the time of the change', async function () {
    const { attributes } = await attributesOf([record(null, created)]);
    assert.equal(last(attributes, 'https://example.com/plain').observedAt, new Date(LATE).toISOString().replace('T', ' ').replace('Z', ''));
  });

  it('Should go on with the oldest change left when the retention has deleted its position', async function () {
    const { subscription } = await attributesOf([]);
    assert.isTrue(subscription.fromBeginning);
  });
});
