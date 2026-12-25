/**
* Copyright (c) 2023, 2024 Intel Corporation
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

const GROUPID = 'timescaledbkafkabridge';
const CLIENTID = 'timescaledbkafkaclient';
const { Kafka } = require('kafkajs');
const config = require('../config/config.json');
const sequelize = require('./utils/tsdb-connect'); // Import sequelize object, Database connection pool managed by Sequelize.
const { QueryTypes } = require('sequelize');
const Logger = require('../lib/logger.js');
const KafkaHealth = require('../lib/kafkaHealth.js');
const HistoryWriter = require('../lib/historyWriter.js');
const NotDeliveredError = require('../lib/notDelivered.js');
const RepeatedRecord = require('../lib/repeatedRecord.js');
const attributeHistoryTable = require('./model/attribute_history.js'); // Import attributeHistory model/table defined
const entityHistoryTable = require('./model/entity_history.js'); // Import entityHistory model/table defined
const attributeHistoryTableName = config.timescaledb.attributeTablename;
const entityHistoryTableName = config.timescaledb.entityTablename;
const runningAsMain = require.main === module;
const logger = new Logger(config);
const history = new HistoryWriter(logger);
const repeated = new RepeatedRecord(logger);

// Rows per statement. Measured: one statement for each row and waiting for it
// wrote 375 rows/s, below what the platform has to take.
const CHUNK = 500;

const kafka = new Kafka({
  clientId: CLIENTID,
  brokers: config.kafka.brokers
});
const consumer = kafka.consumer({ groupId: GROUPID, allowAutoTopicCreation: false });

/**
 * Writes the records of a batch and resolves their offsets only after that, so
 * that a record is never counted as done before the database has it. While the
 * database can't be reached the rest of the batch comes again (#1509).
 */
const eachBatch = async function ({ batch, resolveOffset, heartbeat, isRunning, isStale }) {
  const { topic, partition, messages } = batch;
  const isAttribute = topic === config.timescaledb.attributeTopic;
  const table = isAttribute ? attributeHistoryTable : entityHistoryTable;
  const toRow = isAttribute ? attributeRow : entityRow;
  for (let i = 0; i < messages.length && isRunning() && !isStale(); i += CHUNK) {
    const chunk = messages.slice(i, i + CHUNK);
    try {
      await history.write(table, chunk.map(toRow).filter(row => row !== null));
    } catch (e) {
      if (e instanceof NotDeliveredError) {
        logger.error(`${e.message}. ${chunk.length} records are not done, they come again.`);
        repeated.note(topic, partition, chunk[0].offset);
      }
      throw e;
    }
    resolveOffset(chunk[chunk.length - 1].offset);
    await heartbeat();
  }
};

/** @returns the row of a record of the attribute topic, or null when it holds none */
const attributeRow = function (message) {
  try {
    const body = JSON.parse(message.value);
    if (body.type === undefined) {
      return null;
    }
    const datapoint = {};
    const kafkaTimestamp = Number(message.timestamp);
    const epochDate = new Date(kafkaTimestamp);
    const utcTime = epochDate.toISOString();

    // The record's EVENT time travels in the payload (see debeziumBridge's
    // carryObservedAt): 'YYYY-MM-DD HH:MM:SS.mmm' in UTC. The Kafka record
    // timestamp is only the WRITE time. Stamping the history with arrival
    // time misplaced every historical record: a value re-created from a 2024
    // observation sorted AFTER the deletion that preceded it, so the "most
    // recent" row claimed the attribute was alive while event time says it
    // is deleted -- and every debezium re-snapshot added another arrival-
    // stamped duplicate. With the event time as the hypertable key, an
    // identical re-emission upserts onto the same (id, observedAt,
    // datasetId) row instead of growing the history. The Kafka timestamp
    // stays as the fallback for records carrying no observedAt.
    let eventTime = utcTime;
    if (typeof body.observedAt === 'string') {
      const parsed = new Date(body.observedAt.replace(' ', 'T') + 'Z');
      if (!isNaN(parsed.getTime())) {
        eventTime = parsed.toISOString();
      }
    }

    // Creating datapoint which will be inserted to tsdb
    datapoint.id = body.id;
    datapoint.observedAt = eventTime;
    // Arrival time: when this row was learned, kept separate from the event.
    datapoint.modifiedAt = utcTime;
    datapoint.entityId = body.entityId;
    datapoint.attributeId = body.name;
    datapoint.nodeType = body.nodeType;
    datapoint.deleted = false;
    if ('deleted' in body) {
      datapoint.deleted = body.deleted;
    }
    if ('datasetId' in body) {
      datapoint.datasetId = body.datasetId;
    } else {
      datapoint.datasetId = '@none';
    }
    if ('unitCode' in body) {
      datapoint.unitCode = body.unitCode;
    }
    if ('lang' in body) {
      datapoint.lang = body.lang;
    }
    if ('parentId' in body) {
      datapoint.parentId = body.parentId;
    }
    if (body.type === 'https://uri.etsi.org/ngsi-ld/Property' || body.type === 'https://uri.etsi.org/ngsi-ld/GeoProperty') {
      let value = body.attributeValue;
      if (!isNaN(value)) {
        value = Number(value);
      }
      datapoint.attributeType = body.type;
      datapoint.value = value;
      if (body.valueType !== undefined && body.valueType !== null) {
        datapoint.valueType = body.valueType;
      }
    } else if (body.type === 'https://uri.etsi.org/ngsi-ld/Relationship') {
      datapoint.attributeType = body.type;
      datapoint.value = body.attributeValue;
    } else if (body.type === 'https://uri.etsi.org/ngsi-ld/JsonProperty' || body.type === 'https://uri.etsi.org/ngsi-ld/ListProperty') {
      datapoint.attributeType = body.type;
      datapoint.value = body.attributeValue;
    } else {
      logger.error('Could not send Datapoints: Neither Property, GeoProperty nor Relationship');
      return null;
    }
    return datapoint;
  } catch (e) {
    logger.error('could not process message: ' + e.stack);
    return null;
  }
};

/** @returns the row of a record of the entity topic, or null when it holds none */
const entityRow = function (message) {
  try {
    const body = JSON.parse(message.value);
    if (body.type === undefined) {
      return null;
    }
    const entity = {};
    const kafkaTimestamp = Number(message.timestamp);
    const epochDate = new Date(kafkaTimestamp);
    const utcTime = epochDate.toISOString();

    // Creating datapoint which will be inserted to tsdb
    entity.id = body.id;
    entity.observedAt = utcTime;
    entity.modifiedAt = utcTime;
    entity.type = body.type;
    entity.deleted = false;
    if (body.deleted !== null && body.deleted !== undefined) {
      entity.deleted = body.deleted;
    }
    return entity;
  } catch (e) {
    logger.error('could not process message: ' + e.stack);
    return null;
  }
};

const startListener = async function () {
  const health = new KafkaHealth(consumer, logger);
  let hypertableStatus = false;
  sequelize.authenticate().then(() => {
    logger.info('TSDB connection has been established.');
  })
    .catch(error => {
      logger.error('Unable to connect to TSDB:', error);
      process.exit(1);
    });

  await sequelize.sync().then(() => {
    logger.debug('Succesfully created/synced timescaledb tables ' + attributeHistoryTableName + ' and ' + entityHistoryTableName);
  })
    .catch(error => {
      // without its tables the bridge can't store anything
      logger.error('Unable to create/sync table in timescaledb:', error);
      process.exit(1);
    });

  const createUserQuery = 'CREATE ROLE ' + config.timescaledb.tsdbuser + ';';
  await sequelize.query(createUserQuery, { type: QueryTypes.SELECT }).then(() => {
    logger.info('User ' + config.timescaledb.tsdbuser + 'created');
  }).catch(error => {
    logger.warn('Cannot create user, probably already existing.', error);
  });

  const grantUserQuery = 'GRANT SELECT ON ALL TABLES IN SCHEMA public TO ' + config.timescaledb.tsdbuser + ';';
  await sequelize.query(grantUserQuery, { type: QueryTypes.SELECT }).then(() => {
    logger.info('Granted access to user ' + config.timescaledb.tsdbuser);
  }).catch(error => {
    logger.warn('Cannot grant access to user.', error);
  });
  // check hypertable
  const checkHypertable = async function (tablename) {
    const htChecksqlquery = 'SELECT * FROM timescaledb_information.hypertables WHERE hypertable_name = \'' + tablename + '\';';
    await sequelize.query(htChecksqlquery, { type: QueryTypes.SELECT }).then((hypertableInfo) => {
      if (hypertableInfo.length) {
        hypertableStatus = true;
      }
    })
      .catch(error => {
        logger.warn('Hypertable was not created, creating one', error);
      });

    if (!hypertableStatus) {
      const htCreateSqlquery = 'SELECT create_hypertable(\'' + tablename + '\', \'observedAt\', migrate_data => true);';
      await sequelize.query(htCreateSqlquery, { type: QueryTypes.SELECT }).then((hyperTableCreate) => {
        logger.debug('Hypertable created, return from sql query: ' + JSON.stringify(hyperTableCreate));
      })
        .catch(error => {
          logger.error('Unable to create hypertable', error);
        });
    };
  };
  await checkHypertable(attributeHistoryTableName);
  await checkHypertable(entityHistoryTableName);
  // Kafka topic subscription
  await consumer.connect();
  // From the beginning: only for a group without a position, or one whose
  // position the retention has deleted after a long outage. From the end it
  // would then skip the records that are still there. Writing a record twice
  // changes nothing.
  await consumer.subscribe({ topic: config.timescaledb.attributeTopic, fromBeginning: true });
  await consumer.subscribe({ topic: config.timescaledb.entityTopic, fromBeginning: true });
  // Off, or kafkajs resolves the whole batch when eachBatch returns, also the
  // chunks it didn't write because the loop stopped at a rebalance or shutdown.
  await consumer.run({
    eachBatch,
    eachBatchAutoResolve: false
  }).catch(e => {
    // Rethrow: a consumer.run() that rejects leaves the bridge with no message
    // loop at all, and swallowing it here let startup continue on to declare
    // the pod ready.
    console.error(`[example/consumer] ${e.message}`, e);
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

if (runningAsMain) {
  logger.info('Now staring Kafka listener');
  startListener();
}
