/**
* Copyright (c) 2022 Intel Corporation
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

const { assert } = require('chai');
const chai = require('chai');
global.should = chai.should();

const rewire = require('rewire');
const ToTest = rewire('../lib/ngsildUpdates.js');

const logger = {
  debug: function () {},
  error: function () {}
};

const addSyncOnAttribute = function () {};

describe('Test libNgsildUpdates', function () {
  it('Should post entities with correct path and token for nonOverwrite update using batchMerge', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'id',
        type: 'type'
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          assert.deepEqual(entities, body.entities);
          assert.deepEqual(headers, expHeaders);
          return new Promise(function (resolve) {
            resolve({
              statusCode: 204
            });
          });
        },
        // Stub updateProperties if needed
        updateProperties: function () {},
        replaceEntities: function () {

        }
      };
    };
    const setInterval = function (fun, interv) {
    };

    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(true);
    revert();
  });
  it('Should post entities and filter out datasetId === "@none"', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'id',
        type: 'type',
        attribute: {
          datasetId: '@none',
          value: 'value'
        }
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          entities.forEach(entity => {
            // Check top-level properties
            assert.equal(entity.id, 'id');
            assert.equal(entity.type, 'type');

            // Check attribute properties
            assert.isUndefined(entity.attribute.datasetId, 'datasetId should be filtered out');
            assert.property(entity.attribute, 'value');
            assert.equal(entity.attribute.value, 'value');
          });
          assert.deepEqual(headers, expHeaders);
          return new Promise(function (resolve) {
            resolve({
              statusCode: 204
            });
          });
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(true);
    revert();
  });
  it('Should post body and filter out datasetId === "@none" from attribute array', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'id',
        type: 'type',
        attribute: [
          {
            datasetId: '@none',
            value: 'value'
          },
          {
            datasetId: 'http://example.com#source10',
            value: 'value2'
          }
        ]
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          entities.forEach(entity => {
            assert.deepEqual(entity.id, 'id');
            assert.deepEqual(entity, { id: 'id', type: 'type', attribute: [{ value: 'value' }, { value: 'value2', datasetId: 'http://example.com#source10' }] });
          });
          assert.deepEqual(headers, expHeaders);
          return new Promise(function (resolve) {
            resolve({
              statusCode: 204
            });
          });
        },
        replaceEntities: function () {
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(true);
    revert();
  });
  it('Should post entities and not filter out datasetId !== "@none"', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'id',
        type: 'type',
        attribute: {
          datasetId: 'https://example.com/source1',
          value: 'value'
        }
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          assert.deepEqual(entities, body.entities);
          assert.deepEqual(headers, expHeaders);
          return new Promise(function (resolve) {
            resolve({
              statusCode: 204
            });
          });
        },
        replaceEntities: function () {
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(true);
    revert();
  });
  it('Should create with the token for a nonOverwrite upsert, not upsert', async function () {
    let createEntitiesCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'upsert',
      entities: [{
        id: 'id',
        type: 'type'
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        createEntities: function ([entity], { headers }) {
          createEntitiesCalled = true;
          assert.deepEqual(entity, { id: 'id', type: 'type' });
          assert.deepEqual(headers, expHeaders);
          return {
            statusCode: 201
          };
        },
        replaceEntities: function () {
          throw new Error('an upsert overwrites');
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);

    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    createEntitiesCalled.should.equal(true);
    revert();
  });
  it('Should post body with string entity', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'id',
        type: 'type'
      }],
      overwriteOrReplace: false
    };
    const expHeaders = {
      Authorization: 'Bearer token'
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          entities.forEach(entity => {
            assert.deepEqual(entity.id, 'id');
            assert.deepEqual(entity, { id: 'id', type: 'type' });
          });
          assert.deepEqual(headers, expHeaders);
          return new Promise(function (resolve) {
            resolve({
              statusCode: 204
            });
          });
        },
        replaceEntities: function () {
        }
      };
    };
    const setInterval = function (fun, interv) {
    };

    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    body.entities = JSON.stringify(body.entities);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(true);
    revert();
  });

  it('Should ignore an unparseable entities string without throwing', async function () {
    let batchMergeCalled = false;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    // an unquoted ISO timestamp made a rule-written record unparseable, and
    // the bridge then crashed its whole batch instead of skipping the record
    const body = {
      op: 'update',
      entities: '[{"id":"id","value":2026-08-24T19:19:43.588Z}]',
      overwriteOrReplace: false
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          return new Promise(function (resolve) {
            resolve({ statusCode: 204 });
          });
        },
        replaceEntities: function () {
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(false);
    revert();
  });

  it('Should route IRI-valued properties to updateProperties, not batchMerge', async function () {
    let batchMergeCalled = false;
    let updatePropertiesId = null;
    let updatePropertiesBody = null;
    const config = {
      ngsildUpdates: {
        clientSecretVariable: 'CLIENT_SECRET',
        refreshIntervalInSeconds: 200
      },
      keycloak: {
        ngsildUpdatesAuthService: {
        }
      },
      bridgeCommon: {
        kafkaSyncOnAttribute: 'kafkaSyncOn'
      }
    };
    const Logger = function () {
      return logger;
    };
    const process = {
      env: {
        CLIENT_SECRET: 'client_secret'
      }
    };
    const wasteclass = {
      type: 'Property',
      value: { '@id': 'https://example.com/WC2' }
    };
    const body = {
      op: 'update',
      entities: [{
        id: 'urn:cartridge',
        'https://example.com/hasWasteclass': [wasteclass]
      }],
      overwriteOrReplace: false
    };
    const Ngsild = function () {
      return {
        batchMerge: function (entities, { headers }) {
          batchMergeCalled = true;
          return new Promise(function (resolve) {
            resolve({ statusCode: 204 });
          });
        },
        updateProperties: function ({ id, body, isOverwrite }, { headers }) {
          updatePropertiesId = id;
          updatePropertiesBody = body;
          return new Promise(function (resolve) {
            resolve({ statusCode: 204 });
          });
        },
        replaceEntities: function () {
        }
      };
    };
    const setInterval = function (fun, interv) {
    };
    const Keycloak = function () {
      return {
        grantManager: {
          obtainFromClientCredentials: async function () {
            return new Promise(function (resolve, reject) {
              resolve({
                access_token: {
                  token: 'token'
                }
              });
            });
          }
        }
      };
    };
    const revert = ToTest.__set__('Logger', Logger);
    ToTest.__set__('process', process);
    ToTest.__set__('NgsiLd', Ngsild);
    ToTest.__set__('setInterval', setInterval);
    ToTest.__set__('Keycloak', Keycloak);
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates(body);
    batchMergeCalled.should.equal(false);
    updatePropertiesId.should.equal('urn:cartridge');
    updatePropertiesBody['https://example.com/hasWasteclass'][0]
      .value['@id'].should.equal('https://example.com/WC2');
    revert();
  });
});
describe('Test libNgsildUpdates routing of JSON-LD values', function () {
  // Scorpio's merge (merge entity and batch merge) fails with 22023 on a value
  // which carries a JSON-LD keyword besides @value, like a declared double
  // (#961, #967). Such entities go through the attrs endpoint, like IRI values.
  const DOUBLE = 'http://www.w3.org/2001/XMLSchema#double';
  const run = async function (entities) {
    const calls = { batchMerge: [], updateProperties: [] };
    const ToTest = rewire('../lib/ngsildUpdates.js');
    ToTest.__set__('Logger', function () { return logger; });
    ToTest.__set__('process', { env: { CLIENT_SECRET: 'client_secret' } });
    ToTest.__set__('setInterval', function () {});
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    ToTest.__set__('Keycloak', function () {
      return { grantManager: { obtainFromClientCredentials: async () => ({ access_token: { token: 'token' } }) } };
    });
    ToTest.__set__('NgsiLd', function () {
      return {
        batchMerge: async function (entities) {
          calls.batchMerge.push(entities);
          return { statusCode: 204 };
        },
        updateProperties: async function ({ id, body, isOverwrite }) {
          calls.updateProperties.push({ id, body, isOverwrite });
          return { statusCode: 204 };
        }
      };
    });
    const config = {
      ngsildUpdates: { clientSecretVariable: 'CLIENT_SECRET', refreshIntervalInSeconds: 200 },
      keycloak: { ngsildUpdatesAuthService: {} },
      bridgeCommon: { kafkaSyncOnAttribute: 'kafkaSyncOn' }
    };
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates({ op: 'update', entities, overwriteOrReplace: false });
    return calls;
  };
  const entity = (id, attribute) => ({ id, 'https://example.com/hasTemperature': [attribute] });

  it('Should route a declared double to updateProperties, not batchMerge', async function () {
    const declared = { type: 'Property', value: { '@value': 80, '@type': 'xsd:double' } };
    const calls = await run([entity('urn:pump', declared)]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
    calls.updateProperties[0].id.should.equal('urn:pump');
    calls.updateProperties[0].isOverwrite.should.equal(true);
    assert.deepEqual(calls.updateProperties[0].body['https://example.com/hasTemperature'], [declared]);
  });

  it('Should route a declared double given as an attribute object, not an array', async function () {
    const calls = await run([{ id: 'urn:pump', 'https://example.com/hasTemperature': { type: 'Property', value: { '@value': 80, '@type': DOUBLE } } }]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
  });

  it('Should route a value object with the type alias of the core context', async function () {
    const calls = await run([entity('urn:pump', { type: 'Property', value: { '@value': 80, type: DOUBLE } })]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
  });

  it('Should route a language-tagged value object', async function () {
    const calls = await run([entity('urn:pump', { type: 'Property', value: { '@value': 'Pumpe', '@language': 'de' } })]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
  });

  it('Should route a declared value among several values of a Property', async function () {
    const calls = await run([entity('urn:pump', { type: 'Property', value: [1, { '@value': 80, '@type': DOUBLE }] })]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
  });

  it('Should route a declared value in the valueList of a ListProperty', async function () {
    const calls = await run([entity('urn:pump', { type: 'ListProperty', valueList: [1, { '@value': 80, '@type': DOUBLE }] })]);
    calls.batchMerge.length.should.equal(0);
    calls.updateProperties.length.should.equal(1);
  });

  it('Should keep plain values and a bare @value on batchMerge', async function () {
    const calls = await run([
      entity('urn:a', { type: 'Property', value: 80 }),
      entity('urn:b', { type: 'Property', value: { '@value': 80 } }),
      entity('urn:c', { type: 'Property', value: [1, 2] }),
      entity('urn:d', { type: 'Property', value: null }),
      entity('urn:e', { type: 'JsonProperty', json: { '@value': 1, '@type': DOUBLE, '@id': 'urn:x' } }),
      entity('urn:f', { type: 'Relationship', object: 'urn:x' })
    ]);
    calls.updateProperties.length.should.equal(0);
    calls.batchMerge.length.should.equal(1);
    calls.batchMerge[0].map(e => e.id).should.deep.equal(['urn:a', 'urn:b', 'urn:c', 'urn:d', 'urn:e', 'urn:f']);
  });

  it('Should split a batch into merged plain entities and declared ones through attrs', async function () {
    const calls = await run([
      entity('urn:plain', { type: 'Property', value: 42.5 }),
      entity('urn:declared', { type: 'Property', value: { '@value': 80, '@type': DOUBLE } }),
      entity('urn:iri', { type: 'Property', value: { '@id': 'urn:x' } })
    ]);
    calls.batchMerge.length.should.equal(1);
    calls.batchMerge[0].map(e => e.id).should.deep.equal(['urn:plain']);
    calls.updateProperties.map(c => c.id).should.deep.equal(['urn:declared', 'urn:iri']);
    assert.notProperty(calls.updateProperties[0].body, 'id');
  });
});
describe('Test getFlag', function () {
  it('Should get true', async function () {
    const getFlag = ToTest.__get__('getFlag');
    let flag = getFlag('true');
    flag.should.equal(true);
    flag = getFlag(true);
    flag.should.equal(true);
  });
  it('Should get false', async function () {
    const getFlag = ToTest.__get__('getFlag');
    let flag = getFlag('false');
    flag.should.equal(false);
    flag = getFlag(false);
    flag.should.equal(false);
    flag = getFlag(undefined);
    flag.should.equal(false);
    flag = getFlag(null);
    flag.should.equal(false);
  });
});
describe('Test addSyncOnAttribute', function () {
  const ToTest = rewire('../lib/ngsildUpdates.js');
  it('Should get true', function () {
    const addSyncOnAttribute = ToTest.__get__('addSyncOnAttribute');
    const entities = [
      {
        id: 'id',
        type: 'type'
      },
      {
        id: 'id2',
        type: 'type'
      }
    ];
    const expectedResult = [
      {
        id: 'id',
        type: 'type',
        synchOnAttribute: {
          type: 'Property',
          value: '1.4fzzz'
        }
      },
      {
        id: 'id2',
        type: 'type',
        synchOnAttribute: {
          type: 'Property',
          value: '1.4fzzz'
        }
      }
    ];

    const Math = {
      random: function () {
        return 0.123456789;
      }
    };
    const revert = ToTest.__set__('Math', Math);
    addSyncOnAttribute(entities, 'synchOnAttribute', 1);
    assert.deepEqual(entities, expectedResult);
    revert();
  });
});
describe('Test libNgsildUpdates refusals inside a 207 of a batch merge', function () {
  // NGSI-LD reports the entities a batch merge refused inside a 207 as a
  // BatchOperationResult (CIM 009 6.31.3.1, 5.2.16, 5.2.17). Each of them must
  // be logged as refused, as a 400 is, so the OPC UA chain test sees it.
  const SB001 = { type: 'https://uri.etsi.org/ngsi-ld/errors/InvalidRequest', title: 'Invalid request.', detail: 'SB001', status: 400 };
  const run = async function (answer) {
    const errors = [];
    const ToTest = rewire('../lib/ngsildUpdates.js');
    ToTest.__set__('Logger', function () {
      return { debug: function () {}, error: function (message) { errors.push(message); } };
    });
    ToTest.__set__('process', { env: { CLIENT_SECRET: 'client_secret' } });
    ToTest.__set__('setInterval', function () {});
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    ToTest.__set__('Keycloak', function () {
      return { grantManager: { obtainFromClientCredentials: async () => ({ access_token: { token: 'token' } }) } };
    });
    ToTest.__set__('NgsiLd', function () {
      return { batchMerge: async () => answer };
    });
    const config = {
      ngsildUpdates: { clientSecretVariable: 'CLIENT_SECRET', refreshIntervalInSeconds: 200 },
      keycloak: { ngsildUpdatesAuthService: {} },
      bridgeCommon: { kafkaSyncOnAttribute: 'kafkaSyncOn' }
    };
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates({
      op: 'update',
      overwriteOrReplace: true,
      entities: [{ id: 'urn:a', 'https://example.com/p': { type: 'Property', value: 1 } },
        { id: 'urn:b', 'https://example.com/p': { type: 'Property', value: 2 } }]
    });
    return errors;
  };

  it('Should log an entity refused in a 207 with entityId and error, the standard form', async function () {
    const errors = await run({ statusCode: 207, body: { success: ['urn:b'], errors: [{ entityId: 'urn:a', error: SB001 }] } });
    errors.length.should.equal(1);
    errors[0].should.include('urn:a');
    errors[0].should.include('SB001');
    errors[0].should.not.include('urn:b');
    errors[0].should.include('status code 207');
  });

  it('Should log an entity of a 207 whose refusal is not in the standard form as it is, and as not merged', async function () {
    // id and ProblemDetails are no members of a BatchEntityError (CIM 009 5.2.17)
    const entry = { id: 'urn:a', ProblemDetails: SB001, type: 'Merge' };
    const errors = await run({ statusCode: 207, body: { success: ['urn:b'], errors: [entry] } });
    errors.length.should.equal(2);
    errors[0].should.equal('Entity cannot run merge:' + JSON.stringify(entry) + ' and status code 207');
    errors[1].should.equal('Entity cannot run merge: urn:a is not reported as merged and status code 207');
  });

  it('Should log every refused entity of a 207 on its own', async function () {
    const errors = await run({
      statusCode: 207,
      body: { success: [], errors: [{ entityId: 'urn:a', error: SB001 }, { entityId: 'urn:b', error: SB001 }] }
    });
    errors.length.should.equal(2);
    errors[0].should.include('urn:a');
    errors[1].should.include('urn:b');
  });

  it('Should count a 207 which reports every entity as merged as success', async function () {
    (await run({ statusCode: 207, body: { success: ['urn:a', 'urn:b'], errors: [] } })).length.should.equal(0);
  });

  it('Should log a 207 without a list of errors', async function () {
    // errors is mandatory in a BatchOperationResult (CIM 009 5.2.16)
    for (const body of [{ success: ['urn:a', 'urn:b'] }, null, { errors: 'x' }]) {
      const errors = await run({ statusCode: 207, body });
      errors.length.should.equal(1);
      errors[0].should.equal('Entity cannot run merge: a 207 without a list of errors:' + JSON.stringify(body) + ' and status code 207');
    }
  });

  it('Should log an entity a 207 reports neither merged nor refused', async function () {
    const errors = await run({ statusCode: 207, body: { success: ['urn:b'], errors: [] } });
    errors.length.should.equal(1);
    errors[0].should.equal('Entity cannot run merge: urn:a is not reported as merged and status code 207');
  });

  it('Should log a 400 and a 204 as before', async function () {
    const body = { errors: [{ entityId: 'urn:a', error: SB001 }] };
    const errors = await run({ statusCode: 400, body });
    errors.length.should.equal(1);
    errors[0].should.equal('Entity cannot run merge:' + JSON.stringify(body) + ' and status code 400');
    (await run({ statusCode: 204, body: null })).length.should.equal(0);
  });
});
describe('Test libNgsildUpdates refusals inside a 207 of the attrs route', function () {
  // An entity with an IRI or declared value goes through POST /entities/{id}/attrs.
  // Its 207 is an UpdateResult that lists the refused attributes under
  // notUpdated, each with a reason (CIM 009 5.2.18); each must be logged as
  // refused, as the batch path logs its errors, so the OPC UA chain test sees
  // it (#1211).
  const IRI_ATTR = 'https://example.com/hasWasteclass';
  const run = async function (answer) {
    const errors = [];
    const ToTest = rewire('../lib/ngsildUpdates.js');
    ToTest.__set__('Logger', function () {
      return { debug: function () {}, error: function (message) { errors.push(message); } };
    });
    ToTest.__set__('process', { env: { CLIENT_SECRET: 'client_secret' } });
    ToTest.__set__('setInterval', function () {});
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    ToTest.__set__('Keycloak', function () {
      return { grantManager: { obtainFromClientCredentials: async () => ({ access_token: { token: 'token' } }) } };
    });
    ToTest.__set__('NgsiLd', function () {
      return {
        batchMerge: async () => ({ statusCode: 204 }),
        updateProperties: async () => answer
      };
    });
    const config = {
      ngsildUpdates: { clientSecretVariable: 'CLIENT_SECRET', refreshIntervalInSeconds: 200 },
      keycloak: { ngsildUpdatesAuthService: {} },
      bridgeCommon: { kafkaSyncOnAttribute: 'kafkaSyncOn' }
    };
    const ngsildUpdates = new ToTest(config);
    await ngsildUpdates.ngsildUpdates({
      op: 'update',
      overwriteOrReplace: true,
      entities: [{ id: 'urn:cartridge', [IRI_ATTR]: { type: 'Property', value: { '@id': 'https://example.com/WC1' } } }]
    });
    return errors;
  };

  it('Should log an attribute refused in a 207 with its name and the broker\'s reason', async function () {
    const errors = await run({ statusCode: 207, body: { updated: [], notUpdated: [{ attributeName: IRI_ATTR, reason: 'value not accepted' }] } });
    errors.length.should.equal(1);
    errors[0].should.include('urn:cartridge');
    errors[0].should.include(IRI_ATTR);
    errors[0].should.include('value not accepted');
    errors[0].should.include('status code 207');
  });

  it('Should log every refused attribute of a 207, and one not in the standard form as it is', async function () {
    const entry = { name: 'https://example.com/other', why: 'unknown' };
    const errors = await run({ statusCode: 207, body: { notUpdated: [{ attributeName: IRI_ATTR, reason: 'r1' }, entry] } });
    errors.length.should.equal(2);
    errors[1].should.include(JSON.stringify(entry));
  });

  it('Should log a 207 with an empty or missing list of refused attributes as a refusal', async function () {
    for (const body of [{ updated: [IRI_ATTR], notUpdated: [] }, { updated: [IRI_ATTR] }, null]) {
      const errors = await run({ statusCode: 207, body });
      errors.length.should.equal(1);
      errors[0].should.include('a 207 without a list of refused attributes');
    }
  });

  it('Should log nothing for a 204, and a 400 as before', async function () {
    (await run({ statusCode: 204, body: null })).length.should.equal(0);
    const body = { type: 'https://uri.etsi.org/ngsi-ld/errors/BadRequestData', title: 'Bad request.' };
    const errors = await run({ statusCode: 400, body });
    errors.length.should.equal(1);
    errors[0].should.equal('Entity cannot update properties:' + JSON.stringify(body) + ' and status code 400');
  });
});
describe('Test libNgsildUpdates upsert without overwrite', function () {
  // NGSI-LD's upsert with options=update overwrites (CIM 009 5.6.8, 5.6.2), so
  // an upsert without overwrite is a batch create (5.6.7) of the new entities
  // and a batch update with noOverwrite (5.6.9) of the existing ones.
  const ALREADY = { type: 'https://uri.etsi.org/ngsi-ld/errors/AlreadyExists', title: 'Already exists.', status: 409 };
  const BAD = { type: 'https://uri.etsi.org/ngsi-ld/errors/BadRequestData', title: 'Bad Request Data.', status: 400 };
  const NOT_OVERWRITING = { type: 'https://uri.etsi.org/ngsi-ld/errors/InvalidRequest', title: 'Invalid request.', detail: 'Not Overwriting', status: 400 };
  const entities = [{ id: 'urn:a', type: 'T' }, { id: 'urn:b', type: 'T' }, { id: 'urn:c', type: 'T' }];
  // The answer of the create when the given entities exist and the others are created
  const existing = ids => ({
    statusCode: 207,
    body: { success: entities.map(e => e.id).filter(i => !ids.includes(i)), errors: ids.map(entityId => ({ entityId, error: ALREADY })) }
  });
  const run = async function (createAnswer, updateAnswer, overwriteOrReplace = false, noForward = undefined) {
    const calls = { create: [], update: [], replace: [], errors: [] };
    const ToTest = rewire('../lib/ngsildUpdates.js');
    ToTest.__set__('Logger', function () {
      return { debug: function () {}, error: function (message) { calls.errors.push(message); } };
    });
    ToTest.__set__('process', { env: { CLIENT_SECRET: 'client_secret' } });
    ToTest.__set__('setInterval', function () {});
    ToTest.__set__('addSyncOnAttribute', addSyncOnAttribute);
    ToTest.__set__('Keycloak', function () {
      return { grantManager: { obtainFromClientCredentials: async () => ({ access_token: { token: 'token' } }) } };
    });
    ToTest.__set__('NgsiLd', function () {
      return {
        createEntities: async function (entities, { headers }) {
          calls.create.push({ entities, headers: { ...headers } });
          return createAnswer;
        },
        updateEntities: async function (entities, isOverwrite, { headers }) {
          calls.update.push({ entities, isOverwrite, headers: { ...headers } });
          return updateAnswer;
        },
        replaceEntities: async function (entities, isReplace) {
          calls.replace.push({ entities, isReplace });
          return { statusCode: 204 };
        }
      };
    });
    const config = {
      ngsildUpdates: { clientSecretVariable: 'CLIENT_SECRET', refreshIntervalInSeconds: 200 },
      keycloak: { ngsildUpdatesAuthService: {} },
      bridgeCommon: { kafkaSyncOnAttribute: 'kafkaSyncOn' }
    };
    const ngsildUpdates = new ToTest(config);
    const message = { op: 'upsert', entities: JSON.stringify(entities), overwriteOrReplace };
    if (noForward !== undefined) {
      message.noForward = noForward;
    }
    await ngsildUpdates.ngsildUpdates(message);
    return calls;
  };

  // #1217: noForward needs the write that changes an entity to change kafkaSyncOn too; an append with
  // noOverwrite keeps the old kafkaSyncOn, so the debezium bridge would forward the appended attributes.
  it('Should refuse an upsert without overwrite and with noForward, sending nothing', async function () {
    for (const noForward of [true, 'true']) {
      const calls = await run(existing(['urn:b']), { statusCode: 204 }, false, noForward);
      calls.create.length.should.equal(0);
      calls.update.length.should.equal(0);
      calls.replace.length.should.equal(0);
      calls.errors.length.should.equal(1);
      calls.errors[0].should.include('overwriteOrReplace=false and noForward=true is not supported');
      calls.errors[0].should.include('urn:a');
    }
  });

  it('Should keep an upsert without overwrite and without noForward working', async function () {
    for (const noForward of [undefined, false, 'false']) {
      const calls = await run(existing(['urn:b']), { statusCode: 204 }, false, noForward);
      calls.create.length.should.equal(1);
      calls.update.length.should.equal(1);
      calls.errors.length.should.equal(0);
    }
  });

  it('Should keep an upsert with overwrite and noForward working', async function () {
    const calls = await run(undefined, undefined, true, true);
    calls.replace.length.should.equal(1);
    calls.errors.length.should.equal(0);
  });

  it('Should only create when every entity is new', async function () {
    const calls = await run({ statusCode: 201, body: ['urn:a', 'urn:b', 'urn:c'] });
    calls.create.length.should.equal(1);
    calls.create[0].entities.map(e => e.id).should.deep.equal(['urn:a', 'urn:b', 'urn:c']);
    calls.create[0].headers.Authorization.should.equal('Bearer token');
    calls.update.length.should.equal(0);
    calls.replace.length.should.equal(0);
    calls.errors.length.should.equal(0);
  });

  it('Should update the existing entities with noOverwrite, from a standard 207', async function () {
    const calls = await run({
      statusCode: 207,
      body: { success: ['urn:b'], errors: [{ entityId: 'urn:a', error: ALREADY }, { entityId: 'urn:c', error: ALREADY }] }
    }, { statusCode: 204 });
    calls.update.length.should.equal(1);
    calls.update[0].entities.map(e => e.id).should.deep.equal(['urn:a', 'urn:c']);
    calls.update[0].isOverwrite.should.equal(false);
    calls.update[0].headers.Authorization.should.equal('Bearer token');
    calls.errors.length.should.equal(0);
  });

  it('Should update every entity when all exist, and log nothing', async function () {
    const calls = await run(existing(['urn:a', 'urn:b', 'urn:c']), { statusCode: 204 });
    calls.update[0].entities.map(e => e.id).should.deep.equal(['urn:a', 'urn:b', 'urn:c']);
    calls.errors.length.should.equal(0);
  });

  it('Should log refusals with id and ProblemDetails as they are, and update nothing', async function () {
    // id and ProblemDetails are no members of a BatchEntityError (CIM 009 5.2.17)
    const entries = ['urn:a', 'urn:b'].map(id => ({ id, ProblemDetails: ALREADY, type: 'Create' }));
    const calls = await run({ statusCode: 409, body: { errors: entries } }, { statusCode: 204 });
    calls.update.length.should.equal(0);
    calls.errors.length.should.equal(2);
    calls.errors[0].should.equal('Cannot upsert entity:' + JSON.stringify(entries[0]) + ' and status code 409');
    calls.errors[1].should.equal('Cannot upsert entity:' + JSON.stringify(entries[1]) + ' and status code 409');
  });

  it('Should log an entity the create names neither as created nor as refused, and not update it', async function () {
    const calls = await run({
      statusCode: 207,
      body: { success: ['urn:b'], errors: [{ entityId: 'urn:a', error: ALREADY }] }
    }, { statusCode: 204 });
    calls.update.length.should.equal(1);
    calls.update[0].entities.map(e => e.id).should.deep.equal(['urn:a']);
    calls.errors.should.deep.equal(['Cannot upsert entity: urn:c is not reported as created and status code 207']);
  });

  it('Should log an entity the update names neither as updated nor as refused', async function () {
    const calls = await run(existing(['urn:a', 'urn:b', 'urn:c']), {
      statusCode: 207,
      body: { success: ['urn:a'], errors: [{ entityId: 'urn:b', error: BAD }] }
    });
    calls.errors.length.should.equal(2);
    calls.errors[0].should.match(/^Cannot upsert entity:.*urn:b.*BadRequestData.* and status code 207$/);
    calls.errors[1].should.equal('Cannot upsert entity: urn:c is not reported as updated and status code 207');
  });

  it('Should log no entity as unreported when the answer has no list of successes', async function () {
    const calls = await run(existing(['urn:a']), { statusCode: 400, body: { errors: [] } });
    calls.update.length.should.equal(1);
    calls.errors.length.should.equal(0);
  });

  it('Should log an entity the create refused for another reason and not update it', async function () {
    const calls = await run({
      statusCode: 207,
      body: { success: ['urn:c'], errors: [{ entityId: 'urn:a', error: ALREADY }, { entityId: 'urn:b', error: BAD }] }
    }, { statusCode: 204 });
    calls.update[0].entities.map(e => e.id).should.deep.equal(['urn:a']);
    calls.errors.length.should.equal(1);
    calls.errors[0].should.match(/^Cannot upsert entity:.*urn:b.*BadRequestData.* and status code 207$/);
  });

  it('Should not update when the create refused no entity as existing', async function () {
    const calls = await run({ statusCode: 207, body: { success: ['urn:a', 'urn:c'], errors: [{ entityId: 'urn:b', error: BAD }] } });
    calls.update.length.should.equal(0);
    calls.errors.length.should.equal(1);
  });

  it('Should log a create answer without a list of errors as before', async function () {
    const calls = await run({ statusCode: 400, body: { type: 'https://uri.etsi.org/ngsi-ld/errors/BadRequestData' } });
    calls.update.length.should.equal(0);
    calls.errors.length.should.equal(1);
    calls.errors[0].should.equal('Cannot upsert entity:{"type":"https://uri.etsi.org/ngsi-ld/errors/BadRequestData"} and status code 400');
  });

  it('Should log the entities the update refused, in a 207 and in an answer of any other status', async function () {
    let calls = await run(existing(['urn:a', 'urn:b']), { statusCode: 207, body: { success: ['urn:a'], errors: [{ entityId: 'urn:b', error: BAD }] } });
    calls.errors.length.should.equal(1);
    calls.errors[0].should.include('urn:b');
    calls.errors[0].should.include('status code 207');
    calls = await run(existing(['urn:a', 'urn:b']), { statusCode: 400, body: { errors: [{ entityId: 'urn:a', error: BAD }] } });
    calls.errors.length.should.equal(1);
    calls.errors[0].should.include('urn:a');
    calls.errors[0].should.include('status code 400');
  });

  it('Should log a refusal of an update with nothing to append like any other', async function () {
    // NGSI-LD answers 204 for it (CIM 009 6.16.3.1, 5.6.9), so a refusal is not what was asked for
    const calls = await run(existing(['urn:a']), { statusCode: 404, body: { errors: [{ entityId: 'urn:a', error: NOT_OVERWRITING }] } });
    calls.update.length.should.equal(1);
    calls.errors.length.should.equal(1);
    calls.errors[0].should.include('Not Overwriting');
  });

  it('Should log an update answer without a list of errors', async function () {
    const calls = await run(existing(['urn:a']), { statusCode: 500, body: null });
    calls.errors.length.should.equal(1);
    calls.errors[0].should.equal('Cannot upsert entity:null and status code 500');
  });

  it('Should replace with an upsert when overwriting', async function () {
    const calls = await run(undefined, undefined, true);
    calls.create.length.should.equal(0);
    calls.replace.length.should.equal(1);
    calls.replace[0].isReplace.should.equal(true);
  });
});
describe('Test batchErrors', function () {
  const batchErrors = ToTest.__get__('batchErrors');
  it('Should read the members of the standard, and keep an entry without them as it is', function () {
    const other = { id: 'urn:b', ProblemDetails: { status: 409 }, type: 'Create' };
    const half = { entityId: 'urn:c', ProblemDetails: { status: 400 } };
    assert.deepEqual(batchErrors({ errors: [{ entityId: 'urn:a', error: { status: 400 }, extra: 1 }, other, half] }),
      [{ entityId: 'urn:a', error: { status: 400 } }, other, half]);
  });
  it('Should return null without a list of errors', function () {
    (batchErrors(null) === null).should.equal(true);
    (batchErrors('text') === null).should.equal(true);
    (batchErrors({ success: ['urn:a'] }) === null).should.equal(true);
    (batchErrors({ errors: 'x' }) === null).should.equal(true);
  });
  it('Should keep an entry which is no object as the error', function () {
    assert.deepEqual(batchErrors({ errors: ['oops'] }), [{ entityId: undefined, error: 'oops' }]);
  });
  it('Should tell AlreadyExists only from an error object', function () {
    const isAlreadyExists = ToTest.__get__('isAlreadyExists');
    isAlreadyExists({ error: { type: 'https://uri.etsi.org/ngsi-ld/errors/AlreadyExists' } }).should.equal(true);
    isAlreadyExists({ error: 'https://uri.etsi.org/ngsi-ld/errors/AlreadyExists' }).should.equal(false);
    isAlreadyExists({ error: null }).should.equal(false);
    isAlreadyExists({ error: undefined }).should.equal(false);
  });
});
