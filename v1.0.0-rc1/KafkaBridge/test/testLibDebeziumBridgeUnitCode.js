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

// The unitCode of an attribute as a sub-attribute row (shacl2flink/unit-codes).

const { assert } = require('chai');
const chai = require('chai');
global.should = chai.should();

const rewire = require('rewire');
const ToTest = rewire('../lib/debeziumBridge.js');
const app = rewire('../debeziumBridge/app.js');

const UNIT_CODE = 'https://uri.etsi.org/ngsi-ld/unitCode';
const ATTR = 'https://example.com/hasMotorTemperature';
const SPEED = 'https://example.com/hasSpeed';
const ENTITY_ID = 'urn:example:pump1';
const HASH_LENGTH = 24;

const logger = {
  debug: function () {},
  info: function () {},
  warn: function () {},
  error: function () {}
};

const config = {
  bridgeCommon: {
    kafkaSyncOnAttribute: 'kafkaSyncOn',
    hashLength: HASH_LENGTH
  }
};

const utils = require('../lib/utils.js');
// The hashed id the bridge gives a row whose unhashed id is ENTITY_ID\<rest>.
const hashed = (rest) => `${ENTITY_ID}\\${utils.hashString(rest, HASH_LENGTH)}`;

const attrInstance = ({ value, unitCode, datasetId, observedAt }) => {
  const obj = {
    '@type': ['https://uri.etsi.org/ngsi-ld/Property'],
    'https://uri.etsi.org/ngsi-ld/hasValue': [{ '@value': value }],
    'https://uri.etsi.org/ngsi-ld/modifiedAt': [{
      '@type': 'https://uri.etsi.org/ngsi-ld/DateTime',
      '@value': '2026-01-02T10:00:00.000Z'
    }]
  };
  if (unitCode !== undefined) {
    obj[UNIT_CODE] = [{ '@value': unitCode }];
  }
  if (datasetId !== undefined) {
    obj['https://uri.etsi.org/ngsi-ld/datasetId'] = [{ '@id': datasetId }];
  }
  if (observedAt !== undefined) {
    obj['https://uri.etsi.org/ngsi-ld/observedAt'] = [{
      '@type': 'https://uri.etsi.org/ngsi-ld/DateTime',
      '@value': observedAt
    }];
  }
  return obj;
};

// A Debezium before- or after-image of an entity with the given attributes.
const image = (attributes) => {
  const entity = { '@id': ENTITY_ID, '@type': ['https://example.com/Pump'] };
  Object.assign(entity, attributes);
  return { id: ENTITY_ID, e_types: ['https://example.com/Pump'], entity: JSON.stringify(entity) };
};

const attrId = (datasetId = '@none') => hashed(`${ATTR}\\${datasetId}`);
const unitId = (datasetId = '@none') => hashed(`${ATTR}\\${datasetId}\\${UNIT_CODE}\\@none`);

const unitRow = (code, datasetId = '@none') => ({
  id: unitId(datasetId),
  parentId: attrId(datasetId),
  entityId: ENTITY_ID,
  name: UNIT_CODE,
  type: 'https://uri.etsi.org/ngsi-ld/Property',
  datasetId: '@none',
  attributeValue: code,
  nodeType: '@value'
});

const unitTombstone = (datasetId = '@none') => ({
  id: unitId(datasetId),
  parentId: attrId(datasetId),
  name: UNIT_CODE,
  entityId: ENTITY_ID,
  type: 'https://uri.etsi.org/ngsi-ld/Property',
  datasetId: '@none',
  nodeType: '@value'
});

describe('Test unitCode sub-attribute rows', function () {
  let revert;
  let debeziumBridge;
  beforeEach(function () {
    revert = ToTest.__set__('Logger', function () { return logger; });
    debeziumBridge = new ToTest(config);
  });
  afterEach(function () {
    revert();
  });

  it('Should emit the attribute row and a unit row under it', function () {
    const result = debeziumBridge.parseBeforeAfterEntity(image({
      [ATTR]: [attrInstance({ value: 300.5, unitCode: 'KEL', observedAt: '2026-01-02T09:00:00.000Z' })]
    }));
    assert.deepEqual(result.attributes[UNIT_CODE], [unitRow('KEL')]);
    const attribute = result.attributes[ATTR][0];
    assert.equal(attribute.id, attrId());
    // The column on the attribute row is kept.
    assert.equal(attribute.unitCode, 'KEL');
    assert.equal(attribute.attributeValue, 300.5);
    assert.deepEqual(attribute['https://uri.etsi.org/ngsi-ld/observedAt'],
      [{ '@type': 'https://uri.etsi.org/ngsi-ld/DateTime', '@value': '2026-01-02T09:00:00.000Z' }]);
  });

  it('Should take neither observedAt nor modifiedAt, nor a value type, for the unit row', function () {
    const result = debeziumBridge.parseBeforeAfterEntity(image({
      [ATTR]: [attrInstance({ value: 300.5, unitCode: 'KEL', observedAt: '2026-01-02T09:00:00.000Z' })]
    }));
    const row = result.attributes[UNIT_CODE][0];
    assert.notProperty(row, 'https://uri.etsi.org/ngsi-ld/observedAt');
    assert.notProperty(row, 'https://uri.etsi.org/ngsi-ld/modifiedAt');
    assert.notProperty(row, 'valueType');
    assert.notProperty(row, 'unitCode');
    // Also without observedAt, where the attribute falls back to modifiedAt.
    const result2 = debeziumBridge.parseBeforeAfterEntity(image({
      [ATTR]: [attrInstance({ value: 300.5, unitCode: 'KEL' })]
    }));
    assert.deepEqual(result2.attributes[UNIT_CODE], [unitRow('KEL')]);
  });

  it('Should emit no unit row for an attribute without a unit', function () {
    const result = debeziumBridge.parseBeforeAfterEntity(image({
      [SPEED]: [attrInstance({ value: 12 })]
    }));
    assert.notProperty(result.attributes, UNIT_CODE);
    assert.lengthOf(result.attributes[SPEED], 1);
    assert.notProperty(result.attributes[SPEED][0], 'unitCode');
  });

  it('Should ignore a unitCode without a value', function () {
    const instance = attrInstance({ value: 12 });
    instance[UNIT_CODE] = [];
    const result = debeziumBridge.parseBeforeAfterEntity(image({ [SPEED]: [instance] }));
    assert.notProperty(result.attributes, UNIT_CODE);
  });

  it('Should keep the unit rows of two datasetIds apart', function () {
    const result = debeziumBridge.parseBeforeAfterEntity(image({
      [ATTR]: [
        attrInstance({ value: 1, unitCode: 'KEL', datasetId: 'urn:ds:a' }),
        attrInstance({ value: 2, datasetId: 'urn:ds:b' })
      ]
    }));
    assert.deepEqual(result.attributes[UNIT_CODE], [unitRow('KEL', 'urn:ds:a')]);
    assert.lengthOf(result.attributes[ATTR], 2);
  });

  it('Should leave the unit row untouched by a value-only change', function () {
    const result = debeziumBridge.parse({
      before: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL', observedAt: '2026-01-02T09:00:00.000Z' })] }),
      after: image({ [ATTR]: [attrInstance({ value: 2, unitCode: 'KEL', observedAt: '2026-01-02T09:00:05.000Z' })] })
    });
    assert.deepEqual(Object.keys(result.updatedAttrs), [ATTR]);
    assert.deepEqual(result.insertedAttrs, {});
    assert.deepEqual(result.deletedAttrs, {});
  });

  it('Should update the unit row when the unitCode changes', function () {
    const result = debeziumBridge.parse({
      before: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL' })] }),
      after: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'CEL' })] })
    });
    assert.deepEqual(result.updatedAttrs[UNIT_CODE], [unitRow('CEL')]);
    assert.deepEqual(result.deletedAttrs, {});
  });

  it('Should insert the unit row when a unitCode is added', function () {
    const result = debeziumBridge.parse({
      before: image({ [ATTR]: [attrInstance({ value: 1 })] }),
      after: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL' })] })
    });
    assert.deepEqual(result.insertedAttrs[UNIT_CODE], [unitRow('KEL')]);
  });

  it('Should tombstone the unit row when the unitCode is removed, and keep the attribute', function () {
    const result = debeziumBridge.parse({
      before: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL' })] }),
      after: image({ [ATTR]: [attrInstance({ value: 1 })] })
    });
    assert.deepEqual(result.deletedAttrs, { [UNIT_CODE]: [unitTombstone()] });
    assert.notProperty(result.deletedAttrs, ATTR);
  });

  it('Should tombstone the unit row when the attribute is deleted', function () {
    const result = debeziumBridge.parse({
      before: image({
        [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL' })],
        [SPEED]: [attrInstance({ value: 12 })]
      }),
      after: image({ [SPEED]: [attrInstance({ value: 12 })] })
    });
    assert.deepEqual(result.deletedAttrs[UNIT_CODE], [unitTombstone()]);
    assert.equal(result.deletedAttrs[ATTR][0].id, attrId());
  });

  it('Should tombstone the unit row when the entity is deleted', function () {
    const result = debeziumBridge.parse({
      before: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL' })] }),
      after: null
    });
    assert.isNotNull(result.deletedEntity);
    assert.deepEqual(result.deletedAttrs[UNIT_CODE], [unitTombstone()]);
    assert.equal(result.deletedAttrs[ATTR][0].id, attrId());
  });

  it('Should stamp the unit row with the emission time and the attribute with its observedAt', async function () {
    const FIXED_NOW = Date.UTC(2026, 0, 3, 12, 0, 0);
    const sent = [];
    const revertApp = app.__set__({
      nowMillis: () => FIXED_NOW,
      producer: { sendBatch: async ({ topicMessages }) => { sent.push(...topicMessages); } },
      config: { debeziumBridge: { attributesTopic: 'attributes', entityTopicPrefix: 'entities' } }
    });
    try {
      const result = debeziumBridge.parse({
        before: null,
        after: image({ [ATTR]: [attrInstance({ value: 1, unitCode: 'KEL', observedAt: '2026-01-02T09:00:00.000Z' })] })
      });
      await app.__get__('sendUpdates')(result);
      const rows = sent.filter(t => t.topic === 'attributes')
        .flatMap(t => t.messages.map(m => JSON.parse(m.value)));
      const unit = rows.find(r => r.name === UNIT_CODE);
      const attribute = rows.find(r => r.name === ATTR);
      assert.equal(unit.observedAt, '2026-01-03 12:00:00.000');
      assert.equal(unit.attributeValue, 'KEL');
      assert.equal(attribute.observedAt, '2026-01-02 09:00:00.000');
      assert.equal(attribute.unitCode, 'KEL');
    } finally {
      revertApp();
    }
  });
});
