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

const { assert } = require('chai');
const rewire = require('rewire');

// A bridge's eachMessage as kafkajs calls it: a rejection means that the
// record is not committed and comes again, a resolution that it is done.
const eachMessageOf = async function (app, mocks) {
  const toTest = rewire(app);
  let eachMessage;
  const logged = [];
  toTest.__set__(Object.assign({
    consumer: {
      connect: async () => {},
      subscribe: async () => {},
      run: async options => { eachMessage = options.eachMessage; }
    },
    KafkaHealth: function () { return { start: () => {}, shutdown: () => {} }; },
    process: { on: () => {}, once: () => {} },
    logger: { info: () => {}, debug: () => {}, warn: () => {}, error: line => logged.push(String(line)) }
  }, mocks));
  await toTest.__get__('startListener')();
  return { handle: (value, offset = '41') => eachMessage({ topic: 't', partition: 0, message: { value, timestamp: '1', offset } }), logged };
};

const rejects = async function (promise) {
  try {
    await promise;
  } catch (err) {
    return err;
  }
  assert.fail('the record counts as done, so it is lost');
};

describe('Test the Debezium bridge when a change cannot be passed on', function () {
  const change = (id, value) => JSON.stringify({
    before: null,
    after: {
      id,
      e_types: ['https://example.com/T'],
      entity: JSON.stringify({
        '@id': id,
        '@type': ['https://example.com/T'],
        'https://example.com/a': [{ '@type': ['https://uri.etsi.org/ngsi-ld/Property'], 'https://uri.etsi.org/ngsi-ld/hasValue': [{ '@value': value }] }]
      })
    }
  });
  const bridge = async function (sendBatch) {
    return eachMessageOf('../debeziumBridge/app.js', { producer: { connect: async () => {}, sendBatch } });
  };

  it('Should not count a change as done when Kafka does not take it', async function () {
    const sent = [];
    let up = false;
    const { handle } = await bridge(async batch => {
      if (!up) {
        const err = new Error('There is no leader for this topic-partition');
        err.name = 'KafkaJSNonRetriableError';
        err.retriable = false;
        throw err;
      }
      sent.push(batch);
    });
    const err = await rejects(handle(change('urn:x:1', 1)));
    // else kafkajs stops the consumer instead of handing the record over again
    assert.notStrictEqual(err.retriable, false);
    assert.notInclude(['TypeError', 'RangeError', 'SyntaxError', 'ReferenceError'], err.name);
    up = true;
    await handle(change('urn:x:1', 1));
    assert.equal(sent.length, 1);
  });

  it('Should drop a record that cannot be processed, so that it does not block the topic', async function () {
    const { handle, logged } = await bridge(async () => {});
    await handle('no json');
    await handle(JSON.stringify({ before: null, after: { id: 'urn:x:1', entity: 'no json' } }));
    assert.equal(logged.filter(line => line.includes('could not process message')).length, 2);
  });

  it('Should drop a change that Kafka will never take', async function () {
    const { handle, logged } = await bridge(async () => {
      const tooLarge = Object.assign(new Error('The request included a message larger than the max message size'), { type: 'MESSAGE_TOO_LARGE' });
      throw Object.assign(new Error('wrapped'), { name: 'KafkaJSNonRetriableError', retriable: false, originalError: tooLarge });
    });
    await handle(change('urn:x:big', 1));
    assert.isTrue(logged.some(line => line.includes('urn:x:big') && line.includes('max message size')), JSON.stringify(logged));
  });

  it('Should say which record keeps coming, without dropping it', async function () {
    const { handle, logged } = await bridge(async () => { throw new Error('no leader'); });
    const keeps = () => logged.filter(line => line.includes('keeps coming'));
    for (let i = 0; i < 4; i++) { await rejects(handle(change('urn:x:1', 1), '7')); }
    assert.deepEqual(keeps(), []);
    await rejects(handle(change('urn:x:1', 1), '7'));
    assert.equal(keeps().length, 1);
    assert.include(keeps()[0], 't/0 offset 7');
    assert.include(keeps()[0], '5 times');
    // not a line for each time, as an outage can last for hours
    for (let i = 0; i < 20; i++) { await rejects(handle(change('urn:x:1', 1), '7')); }
    assert.equal(keeps().length, 3);
    // another record counts from the start
    await rejects(handle(change('urn:x:1', 1), '8'));
    assert.equal(keeps().length, 3);
  });

  it('Should have an idempotent producer, so that a late retry does not put an old value last', function () {
    const toTest = rewire('../debeziumBridge/app.js');
    assert.deepEqual(toTest.__get__('producerOptions'), { idempotent: true });
  });
});

describe('Test the NGSI-LD updates bridge when an update cannot be passed on', function () {
  const update = entities => JSON.stringify({ op: 'update', overwriteOrReplace: false, noForward: false, entities });
  const bridge = async function (batchMerge, updateToken) {
    const ToTest = rewire('../lib/ngsildUpdates.js');
    ToTest.__set__({
      NgsiLd: function () { return { batchMerge, replaceEntities: batchMerge, createEntities: batchMerge, updateEntities: batchMerge }; },
      Keycloak: function () {
        return { grantManager: { obtainFromClientCredentials: updateToken || (async () => ({ access_token: { token: 't' } })) } };
      },
      setInterval: () => {},
      Logger: function () { return { info: () => {}, debug: () => {}, error: () => {} }; }
    });
    const state = new ToTest({
      ngsildUpdates: { clientSecretVariable: 'X', refreshIntervalInSeconds: 1 },
      keycloak: { ngsildUpdatesAuthService: {} },
      bridgeCommon: { kafkaSyncOnAttribute: 'kafkaSyncOn' }
    });
    return eachMessageOf('../ngsildUpdates/app.js', { state });
  };

  it('Should not count an update as done when the context broker cannot be reached', async function () {
    for (const code of ['ECONNREFUSED', 'ECONNRESET', 'ETIMEDOUT', 'ENOTFOUND', 'EAI_AGAIN']) {
      const { handle } = await bridge(async () => { throw Object.assign(new Error('connect ' + code), { code }); });
      const err = await rejects(handle(update([{ id: 'urn:x:1', type: 'T' }])));
      assert.include(err.message, code);
    }
  });

  it('Should not count an update as done when the context broker is not ready', async function () {
    const upsert = overwriteOrReplace => JSON.stringify({ op: 'upsert', overwriteOrReplace, noForward: false, entities: [{ id: 'urn:x:1', type: 'T' }] });
    for (const statusCode of [429, 502, 503, 504]) {
      const { handle } = await bridge(async () => ({ statusCode, body: null }));
      for (const record of [update([{ id: 'urn:x:1', type: 'T' }]), upsert(true), upsert(false)]) {
        const err = await rejects(handle(record));
        assert.include(err.message, String(statusCode));
      }
    }
  });

  it('Should say which update keeps coming', async function () {
    const { handle, logged } = await bridge(async () => ({ statusCode: 503, body: null }));
    for (let i = 0; i < 5; i++) { await rejects(handle(update([{ id: 'urn:x:1', type: 'T' }]))); }
    assert.equal(logged.filter(line => line.includes('keeps coming') && line.includes('t/0 offset 41')).length, 1);
  });

  it('Should not count an update as done when no token can be had for it', async function () {
    let first = true;
    const { handle } = await bridge(async () => ({ statusCode: 204 }), async () => {
      // the one at the start is not awaited by anyone
      if (first) { first = false; return undefined; }
      throw new Error('connect ECONNREFUSED keycloak');
    });
    await rejects(handle(update([{ id: 'urn:x:1', type: 'T' }])));
  });

  it('Should drop a record that cannot be processed or that the broker refuses', async function () {
    let calls = 0;
    const { handle } = await bridge(async () => { calls++; return { statusCode: 400, body: {} }; });
    await handle('no json');
    await handle(JSON.stringify({ op: 'upsert', overwriteOrReplace: true, entities: null }));
    await handle(update([{ id: 'urn:x:1', type: 'T' }]));
    assert.equal(calls, 1);
    // 500 may be the record's own fault, as 4xx: repeating would block the topic
    const failing = await bridge(async () => ({ statusCode: 500, body: {} }));
    await failing.handle(update([{ id: 'urn:x:1', type: 'T' }]));
    // an error of the bridge's own, not of the network
    const broken = await bridge(async () => { throw Object.assign(new TypeError('The "chunk" argument'), { code: 'ERR_INVALID_ARG_TYPE' }); });
    await broken.handle(update([{ id: 'urn:x:1', type: 'T' }]));
  });
});
