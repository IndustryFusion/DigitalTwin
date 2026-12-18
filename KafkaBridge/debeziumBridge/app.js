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

const GROUPID = 'debeziumBridgeGroup';
const CLIENTID = 'ngsildkafkaclient';
const { Kafka } = require('kafkajs');
const config = require('../config/config.json');
const DebeziumBridge = require('../lib/debeziumBridge.js');
const Logger = require('../lib/logger.js');
const KafkaHealth = require('../lib/kafkaHealth.js');
const NotDeliveredError = require('../lib/notDelivered.js');
const RepeatedRecord = require('../lib/repeatedRecord.js');
const runningAsMain = require.main === module;

const debeziumBridge = new DebeziumBridge(config);
const logger = new Logger(config);

const kafka = new Kafka({
  clientId: CLIENTID,
  brokers: config.kafka.brokers
});

const consumer = kafka.consumer({ groupId: GROUPID, allowAutoTopicCreation: false });
// idempotent, as the MQTT bridge's: without it a request that timed out can be
// appended after the one behind it, and an old value would be the last one.
const producerOptions = { idempotent: true };
const producer = kafka.producer(producerOptions);

// What Kafka says of a record it will never take, however often it comes.
const REFUSED_FOR_GOOD = ['MESSAGE_TOO_LARGE', 'RECORD_LIST_TOO_LARGE', 'INVALID_RECORD', 'INVALID_TIMESTAMP'];

const refusedForGood = function (err) {
  for (let e = err; e !== undefined && e !== null; e = e.originalError) {
    if (REFUSED_FOR_GOOD.includes(e.type)) {
      return e;
    }
  }
  return null;
};

const startListener = async function () {
  const health = new KafkaHealth(consumer, logger);
  const repeated = new RepeatedRecord(logger);
  await consumer.connect();
  // A position the topic's retention has deleted goes on with the oldest
  // change left: each one carries the time it was made (#1513), so a late one
  // can't win over a newer one.
  await consumer.subscribe({ topic: config.debeziumBridge.topic, fromBeginning: true });
  await producer.connect();

  await consumer.run({
    eachMessage: async ({ topic, partition, message }) => {
      try {
        const body = JSON.parse(message.value);
        const result = await debeziumBridge.parse(body);
        if (result !== null) {
          await sendUpdates({
            entity: result.entity,
            deletedEntity: result.deletedEntity,
            updatedAttrs: result.updatedAttrs,
            deletedAttrs: result.deletedAttrs,
            insertedAttrs: result.insertedAttrs,
            changedAt: changeTime(body)
          });
        }
      } catch (e) {
        if (e instanceof NotDeliveredError) {
          logger.error(`${e.message}. The change is not done, it comes again.`);
          repeated.note(topic, partition, message.offset);
          throw e;
        }
        // the record's own fault: dropped, or it would block the topic
        logger.error('could not process message: ' + e.stack);
      }
    }
  }).catch(e => {
    // Rethrow: a consumer.run() that rejects leaves the bridge with no message
    // loop at all, and swallowing it here let startup continue on to declare
    // the pod ready.
    logger.error(`[StateUpdater/consumer] ${e.message}`, e);
    throw e;
  });

  const errorTypes = ['unhandledRejection', 'uncaughtException'];
  const signalTraps = ['SIGTERM', 'SIGINT', 'SIGUSR2'];

  errorTypes.map(type =>
    process.on(type, async e => {
      try {
        console.log(`process.on ${type}`);
        console.error(e);
        health.shutdown();
        await consumer.disconnect();
        // Non-zero: this path is only reached on an unhandled error, and
        // exiting 0 made a crash-looping bridge indistinguishable from a clean
        // stop in kubectl and in any exit-code based alerting.
        process.exit(1);
      } catch (_) {
        process.exit(1);
      }
    }));

  signalTraps.map(type =>
    process.once(type, async () => {
      try {
        health.shutdown();
        await consumer.disconnect();
      } finally {
        process.kill(process.pid, type);
      }
    }));
  try {
    health.start();
  } catch (err) {
    logger.error(err);
  }
};

// observedAt is DATA; the Kafka record timestamp is TRANSPORT metadata. They
// used to be the same field, which meant retention.ms -- a storage policy
// measured against the record timestamp -- was being applied to an event time.
// The kms model observes at 2024-02-28, so every attribute record was born two
// and a half years older than any sane retention and Kafka deleted it on
// contact. Measured: three snapshot bursts of 249 records each, and
// iff.ngsild.attributes read back with logStart == logEnd every time. The
// pipeline still looked healthy because the job consumes records in flight --
// but there was no replay, no restart recovery and no way to observe anything.
//
// So observedAt now travels IN the payload and the record keeps its write-time
// stamp. Event-time semantics are unchanged: attributes_view still orders by
// observedAt, so which value wins is still decided by when it was observed and
// never by when it arrived.
//
// The wire format is a SQL timestamp -- 'YYYY-MM-DD HH:MM:SS.mmm' in UTC --
// because that is what Flink's json format parses by default, and what SQLite
// compares lexicographically in the oracle. An ISO string with 'T' and 'Z'
// would fail Flink's parse and, with json.ignore-parse-errors, become NULL
// without a word. Epoch millis would parse, but the SPARQL rules compare
// observedAt against xsd:dateTime literals, so it has to be a timestamp.
// A seam for the fallback below, so tests can pin it rather than mock the
// global clock -- the same rewire pattern the tests already use for config and
// producer.
const nowMillis = function () { return Date.now(); };

// changeTime <Debezium record>: when the database made the change, which
// Debezium sends with each record (source.ts_ms; the time of the snapshot for
// one read in a snapshot). The time of processing only for a record without it.
const changeTime = function (body) {
  const millis = body && body.source ? Number(body.source.ts_ms) : NaN;
  return Number.isFinite(millis) && millis > 0 ? millis : nowMillis();
};

const asSqlTimestamp = function (millis) {
  return new Date(millis).toISOString().replace('T', ' ').replace('Z', '');
};

const carryObservedAt = function (val, changedAt) {
  let observedAt = null;
  try {
    observedAt = new Date(val['https://uri.etsi.org/ngsi-ld/observedAt'][0]['@value']).getTime();
    delete (val['https://uri.etsi.org/ngsi-ld/observedAt']);
  } catch (err) {}
  // An attribute carrying no observedAt is observed when it was changed.
  // Leaving it null instead would make such an attribute lose every comparison
  // in the dedup and disappear.
  val.observedAt = asSqlTimestamp(
    (observedAt !== null && !isNaN(observedAt)) ? observedAt : changedAt);
};

/**
 * send batch of ngsild updates from debezium to respective kafka/sql topic
 * @param entity {object}- the entity object
 * @param updateAttrs {object} - contains the list of attributes of the entity which are changed
 * @param deleteAttrs {object} - contains the list of attributes of the entity which have to be deleted
 * @returns
 */
const sendUpdates = async function ({ entity, deletedEntity, updatedAttrs, deletedAttrs, insertedAttrs, changedAt }) {
  const at = changedAt || nowMillis();
  let removeType = false;
  let updateOnly = false;

  // Remember deletion after subclasses have been determined.
  // Then remove type later
  if (deletedEntity !== undefined && deletedEntity !== null) {
    entity = deletedEntity;
    removeType = true;
  }
  // if attributes are updated ONLY - no entity refresh/update is needed
  if (updatedAttrs !== undefined && updatedAttrs !== null && Object.keys(updatedAttrs).length > 0 &&
      (insertedAttrs === undefined || insertedAttrs === null || Object.keys(insertedAttrs).length === 0) &&
      (deletedAttrs === undefined || deletedAttrs === null || Object.keys(deletedAttrs).length === 0)) {
    updateOnly = true;
  }

  if (entity === null || entity.id === undefined || entity.id === null || entity.type === undefined || entity.type === null) {
    logger.warn('No entity definition given. Will not forward updates.');
    return;
  }

  const genKey = entity.id;

  const topicMessages = [];
  // if only updates are detected, no update of entity is needed
  if (!updateOnly) {
    // let subClasses = await getSubClasses(entity.type);
    // if (subClasses.length === 0) {
    //   subClasses = [entity.type];
    // }
    // Now remove type. This has been determined earlier.
    if (removeType) {
      // delete of entities is done by set everything to NULL
      entity.deleted = true;
    }

    const obj = {};
    const entityTopic = config.debeziumBridge.entityTopicPrefix;
    obj.topic = entityTopic;
    obj.messages = [{
      key: genKey,
      value: JSON.stringify(entity)
    }];
    topicMessages.push(obj);
  }

  if (deletedAttrs !== null && deletedAttrs !== undefined && Object.keys(deletedAttrs).length > 0) {
    // Flatmap the array, i.e. {key: k, value: [m1, m2]} => [{key: k, value: m1}, {key: k, value: m2}]
    //
    // A delete is an event of its own: it is observed when the deleter acts,
    // not when the deleted value was. The tombstone therefore carries the
    // DELETION time, and the ordinary event-time ordering applies to it like
    // to any other record -- a value observed after the deletion wins, a
    // value observed before it stays deleted.
    //
    // The tombstone briefly carried the deleted value's own observedAt
    // instead, so that re-publishing a historical value could resurrect the
    // attribute. That made the tombstone lie about when the deletion
    // happened, and it broke as soon as the store's latest-written value
    // differed from the event-time incumbent: the tombstone then carried a
    // timestamp that out- or under-ranked in surprising ways, and a
    // measured delete+recreate left the attribute reported as absent while
    // the broker showed it present. The consequence of deletion-time
    // stamping is deliberate: restoring an attribute after a deletion
    // requires a value observed at or after the deletion -- re-publication
    // of history does not undo a deletion. The deletion time is that of the
    // change in the database, not of its processing: a bridge that is behind
    // stamped an old deletion later than the re-creation after it (#1513).
    const deletionMillis = at;
    const deleteMessages = Object.entries(deletedAttrs).flatMap(([key, value]) =>
      value.map(val => {
        val.deleted = true;
        val.synced = true;
        // Drop the deleted value's own observedAt: the tombstone must carry
        // the deletion time, and every instance of the attribute is deleted
        // at the same instant.
        delete (val['https://uri.etsi.org/ngsi-ld/observedAt']);
        val.observedAt = asSqlTimestamp(deletionMillis);
        return { key: genKey, value: JSON.stringify(val) };
      })
    );
    topicMessages.push({
      topic: config.debeziumBridge.attributesTopic,
      messages: deleteMessages
    });
  }
  if (updatedAttrs !== null && updatedAttrs !== undefined && Object.keys(updatedAttrs).length > 0) {
    // Flatmap the array, i.e. {key: k, value: [m1, m2]} => [{key: k, value: m1}, {key: k, value: m2}]
    const updateMessages = Object.entries(updatedAttrs).flatMap(([key, value]) => {
      return value.map(val => {
        val.synced = true;
        carryObservedAt(val, at);
        return { key: genKey, value: JSON.stringify(val) };
      });
    });
    topicMessages.push({
      topic: config.debeziumBridge.attributesTopic,
      messages: updateMessages
    });
  }
  if (insertedAttrs !== null && insertedAttrs !== undefined && Object.keys(insertedAttrs).length > 0) {
    // Flatmap the array, i.e. {key: k, value: [m1, m2]} => [{key: k, value: m1}, {key: k, value: m2}]
    const insertMessages = Object.entries(insertedAttrs).flatMap(([key, value]) => {
      return value.map(val => {
        val.synced = true;
        carryObservedAt(val, at);
        return { key: genKey, value: JSON.stringify(val) };
      });
    });
    topicMessages.push({
      topic: config.debeziumBridge.attributesTopic,
      messages: insertMessages
    });
  }
  try {
    await producer.sendBatch({ topicMessages });
  } catch (err) {
    const refusal = refusedForGood(err);
    if (refusal === null) {
      throw new NotDeliveredError(`could not send a change of ${entity.id} to Kafka`, err);
    }
    logger.error(`Kafka refuses a change of ${entity.id} for good, dropped: ${refusal.message}`);
  }
};
if (runningAsMain) {
  logger.info('Now starting Kafka listener');
  startListener();
}
