/**
* Copyright (c) 2017, 2020, 2023 Intel Corporation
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
const { Kafka, logLevel } = require('kafkajs');
const { Partitioners } = require('kafkajs');
const ngsildMapper = require('./spb_ngsild_mapper');
const Logger = require('../lib/logger');
const dataSchema = require('./schemas/data.json');
const Validator = require('jsonschema').Validator;
const Cache = require('../lib/cache');

// let me;
const MESSAGE_TYPE = {
  WITHSEQ: {
    NBIRTH: 'NBIRTH',
    DBIRTH: 'DBIRTH',
    NDATA: 'NDATA',
    DDATA: 'DDATA',
    DDEATH: 'DDEATH'
  },
  CMD: {
    NCMD: 'NCMD',
    DCMD: 'DCMD'
  },
  NDEATH: 'NDEATH'
};

// Round Robin partitioner used to handle single clients with
// too high throughput
const RoundRobinPartitioner = () => {
  let curPartition = 0;
  return ({ partitionMetadata }) => {
    const numPartitions = partitionMetadata.length;
    const partition = curPartition % numPartitions;
    curPartition++;
    return partition;
  };
};

// Bound on how many messages the bridge will hold while Kafka is unavailable.
// Reaching it is a hard failure rather than a drop -- see enforceLimit.
const DEFAULT_MAX_BUFFERED_MESSAGES = 50000;

// How long delivery may be stuck before the bridge gives up and restarts. With
// awaitDelivery the buffer stays tiny, so a count limit alone would never
// notice a Kafka outage -- the bridge would just stop acknowledging and sit
// there looking healthy, which is the failure this whole branch is about.
const DEFAULT_MAX_DELIVERY_STALL_MS = 300000;

// How long the bridge may be without a Kafka producer before it gives up and
// restarts, whether or not a message waits. It keeps trying until then, so this
// is for a client that cannot recover, not for a Kafka that comes up late.
// Longer than the 10 minutes after which the kubelet forgets earlier restarts:
// the same pod answers EMQX's authentication, and a growing restart back-off
// would keep every MQTT client out while Kafka is down.
const DEFAULT_MAX_PRODUCER_CONNECT_MS = 900000;

// Pause between two attempts to connect, on top of the client's own retries.
const PRODUCER_RECONNECT_MS = 5000;

// @brief Aggregates messages for periodic executed Kafka producer
class KafkaAggregator {
  /**
   * @param config
   * @param onFatal called when the bridge can no longer guarantee delivery.
   *        app.js routes this into MqttHealth so it removes /tmp/healthy and
   *        exits, the same way a dead consumer or a dead broker connection does.
   */
  constructor (config, onFatal) {
    this.logger = new Logger(config);
    this.config = config;
    this.spbMessageArray = [];
    this.ngsildMessageArray = [];
    // Resolved when the batch a message went out in was acknowledged by Kafka.
    // This is what lets the MQTT side withhold its PUBACK until then.
    this.waiters = { spbMessageArray: [], ngsildMessageArray: [] };
    // When the oldest still-undelivered message in each buffer arrived.
    this.pendingSince = { spbMessageArray: null, ngsildMessageArray: null };
    this.running = false;
    this.flushing = false;
    this.flushTimer = null;
    const kafkaConfig = config.mqtt.kafka || {};
    this.maxBufferedMessages = kafkaConfig.maxBufferedMessages || DEFAULT_MAX_BUFFERED_MESSAGES;
    this.maxDeliveryStallMs = kafkaConfig.maxDeliveryStallMs || DEFAULT_MAX_DELIVERY_STALL_MS;
    this.maxProducerConnectMs = kafkaConfig.maxProducerConnectMs || DEFAULT_MAX_PRODUCER_CONNECT_MS;
    this.connectDeadline = null;
    this.connectTimer = null;
    // Withhold the MQTT acknowledgement until Kafka has the message. Set false
    // to go back to acknowledging on receipt, which is faster and lossy.
    this.awaitDelivery = kafkaConfig.awaitDelivery !== false;
    this.onFatal = onFatal || (reason => {
      this.logger.error(`Kafka aggregator cannot guarantee delivery: ${reason}`);
      process.exit(1);
    });
    try {
      const kafka = new Kafka({
        logLevel: logLevel.INFO,
        brokers: config.kafka.brokers,
        clientId: 'spBFrontend-metrics',
        requestTimeout: config.mqtt.kafka.requestTimeout,
        retry: {
          maxRetryTime: config.mqtt.kafka.maxRetryTime,
          retries: config.mqtt.kafka.retries
        }
      });
      // idempotent pins maxInFlightRequests to 1 and acks to -1. Without it a
      // retried batch can be appended after the batch behind it, and since these
      // messages carry no explicit timestamp the record timestamp is assigned on
      // append -- so a reordered retry makes a stale value win the
      // ROW_NUMBER() ... ORDER BY ts DESC dedup that reads this topic.
      const producerOptions = { idempotent: true };
      if (config.mqtt.kafka.partitioner === 'roundRobinPartitioner') {
        producerOptions.createPartitioner = RoundRobinPartitioner;
        this.kafkaProducer = kafka.producer(producerOptions);
        this.logger.info('Round Robin partitioner enforced');
      } else {
        producerOptions.createPartitioner = Partitioners.DefaultPartitioner;
        this.kafkaProducer = kafka.producer(producerOptions);
        this.logger.info('Default partitioner is used');
      }
      const { CONNECT, DISCONNECT } = this.kafkaProducer.events;
      this.kafkaProducer.on(DISCONNECT, e => {
        this.logger.warn(`SparkplugB Metric producer disconnected!: ${e.timestamp}`);
        this.connectProducer();
      });
      this.kafkaProducer.on(CONNECT, e => this.logger.info('Kafka SparkplugB metric producer connected: ' + e));
      this.connectProducer();
    } catch (e) {
      this.onFatal('could not create the Kafka producer: ' + e);
    }
  }

  // The client gives up after its retries, and nothing else would ever notice:
  // the bridge would stay without a producer, with a healthy pod.
  connectProducer () {
    if (this.connectDeadline !== null) {
      return;
    }
    this.connectDeadline = setTimeout(() => {
      this.stopConnecting();
      this.onFatal(`no Kafka producer for ${Math.round(this.maxProducerConnectMs / 1000)}s`);
    }, this.maxProducerConnectMs);
    const attempt = () => {
      this.connectTimer = null;
      this.kafkaProducer.connect().then(
        () => this.stopConnecting(),
        err => {
          this.logger.error('Could not connect Kafka producer: ' + err);
          if (this.connectDeadline !== null) {
            this.connectTimer = setTimeout(attempt, PRODUCER_RECONNECT_MS);
          }
        });
    };
    attempt();
  }

  stopConnecting () {
    clearTimeout(this.connectDeadline);
    clearTimeout(this.connectTimer);
    this.connectDeadline = null;
    this.connectTimer = null;
  }

  start (timer) {
    this.running = true;
    this.flushIntervalMs = timer;
    this.scheduleFlush();
  }

  // Self-scheduling rather than setInterval: the previous flush has to settle
  // before the next one starts. With setInterval a send that took its full
  // requestTimeout piled up hundreds of concurrent flushes behind it, and the
  // buffer below could never bound anything because nothing waited for it.
  scheduleFlush () {
    if (!this.running) {
      return;
    }
    this.flushTimer = setTimeout(() => {
      this.flushTimer = null;
      this.runFlushCycle();
    }, this.flushIntervalMs);
  }

  runFlushCycle () {
    this.flushing = true;
    this.checkStall();
    // The catch is what keeps the loop alive: an unexpected throw in here
    // would otherwise break the chain and stop every future flush, silently.
    this.flush()
      .catch(err => {
        this.logger.error('Unexpected error while flushing to Kafka: ' + err);
        return false;
      })
      .then(delivered => {
        this.flushing = false;
        // Straight on to the next batch when there is more and the last send
        // worked; wait a linger when it did not, so a broker outage does not
        // become a hot retry loop.
        if (delivered && this.hasPending()) {
          this.runFlushCycle();
        } else {
          this.scheduleFlush();
        }
      });
  }

  // With awaitDelivery the sender is blocked on us, so waiting out the linger
  // would add it to every single message's latency.
  requestImmediateFlush () {
    if (!this.running || this.flushing || this.flushTimer === null) {
      return;
    }
    clearTimeout(this.flushTimer);
    this.flushTimer = null;
    this.runFlushCycle();
  }

  hasPending () {
    return this.spbMessageArray.length > 0 || this.ngsildMessageArray.length > 0;
  }

  async flush () {
    // If config enabled for producing kafka message on SparkPlugB topic
    const spb = await this.sendBuffer('spbMessageArray', this.config.mqtt.sparkplug.spBkafKaTopic);
    // If config enabled for producing kafka message on NGSI-LDSpB topic
    const ngsild = await this.sendBuffer('ngsildMessageArray', this.config.mqtt.sparkplug.ngsildKafkaTopic);
    return spb && ngsild;
  }

  /**
   * Send one buffer, and keep its messages if the send fails.
   *
   * The buffer used to be cleared in the same tick the send was started, so a
   * rejected send lost the whole batch with nothing but a log line.
   *
   * @returns false if the send failed, so the caller can back off
   */
  async sendBuffer (bufferName, topic) {
    const messages = this[bufferName];
    if (messages.length === 0) {
      return true;
    }
    const waiters = this.waiters[bufferName];
    this[bufferName] = [];
    this.waiters[bufferName] = [];
    this.logger.debug('will now deliver Kafka message  on topic :  ' + topic + ' with ' + messages.length + ' messages');
    try {
      await this.kafkaProducer.send({ topic, messages });
    } catch (err) {
      this.logger.error('Could not send message to Kafka on topic: ' + topic + ' with error msg:  ' + err);
      // In front of whatever arrived while this batch was in flight, so a retry
      // does not reorder the stream. The waiters stay unresolved, which is what
      // keeps the MQTT acknowledgement withheld.
      this[bufferName] = messages.concat(this[bufferName]);
      this.waiters[bufferName] = waiters.concat(this.waiters[bufferName]);
      this.enforceLimit(bufferName, topic);
      return false;
    }
    this.pendingSince[bufferName] = this[bufferName].length === 0 ? null : Date.now();
    waiters.forEach(resolve => resolve());
    return true;
  }

  // Holding messages forever is its own silent failure: memory grows without
  // bound and nothing observes it. Past the cap, say so and let the pod restart.
  enforceLimit (bufferName, topic) {
    if (this[bufferName].length > this.maxBufferedMessages) {
      this.onFatal(`Kafka unreachable and ${this[bufferName].length} messages are buffered for ${topic} ` +
        `(limit ${this.maxBufferedMessages}); undelivered messages will be lost`);
    }
  }

  // A bridge that has stopped acknowledging is not losing anything, but it is
  // also not doing its job, and it would otherwise sit there indefinitely with
  // a healthy pod. Restarting also ends the MQTT session, which is what makes
  // the broker redeliver everything we never acknowledged.
  checkStall () {
    ['spbMessageArray', 'ngsildMessageArray'].forEach(bufferName => {
      const since = this.pendingSince[bufferName];
      if (since === null) {
        return;
      }
      const stalled = Date.now() - since;
      if (stalled > this.maxDeliveryStallMs) {
        this.onFatal(`nothing delivered to Kafka for ${Math.round(stalled / 1000)}s ` +
          `with ${this[bufferName].length} messages waiting`);
      }
    });
  }

  stop () {
    this.running = false;
    this.stopConnecting();
    if (this.flushTimer !== null) {
      clearTimeout(this.flushTimer);
      this.flushTimer = null;
    }
  }

  /**
   * @returns a promise that settles when this message is in Kafka. Callers that
   *          do not care can ignore it; the MQTT side awaits it before
   *          acknowledging, which is what makes a Kafka outage backpressure
   *          rather than data loss.
   */
  addMessage (message, topic) {
    let bufferName = null;
    if (topic === this.config.mqtt.sparkplug.spBkafKaTopic) {
      bufferName = 'spbMessageArray';
    } else if (topic === this.config.mqtt.sparkplug.ngsildKafkaTopic) {
      bufferName = 'ngsildMessageArray';
    } else {
      return Promise.resolve();
    }
    this[bufferName].push(message);
    if (this.pendingSince[bufferName] === null) {
      this.pendingSince[bufferName] = Date.now();
    }
    this.enforceLimit(bufferName, topic);
    if (!this.awaitDelivery) {
      return Promise.resolve();
    }
    const delivered = new Promise(resolve => this.waiters[bufferName].push(resolve));
    this.requestImmediateFlush();
    return delivered;
  }
}

module.exports = class SparkplugHandler {
  /**
   * @param config
   * @param onFatal called when delivery to Kafka can no longer be guaranteed,
   *        so the caller can fail the pod rather than drop measurements quietly.
   */
  constructor (config, onFatal) {
    const logger = new Logger(config);
    this.topics_subscribe = config.mqtt.sparkplug.topics.subscribe;
    this.topics_publish = config.mqtt.sparkplug.topics.publish;

    const validator = new Validator();
    const cache = new Cache(config);
    this.kafkaAggregator = new KafkaAggregator(config, onFatal);
    this.kafkaAggregator.start(config.mqtt.kafka.linger);

    this.logger = logger;
    this.cache = cache;
    this.token = null;
    this.config = config;
    this.validator = validator;
  }

  async init () {
    await this.cache.init();
  }

  stopAggregator () {
    this.kafkaAggregator.stop();
  };

  getToken (did) {
    /* jshint unused:false */
    return new Promise(function (resolve, reject) {
      resolve(null);
    });
  };

  /* Validate SpB Node & Device are with proper seq number and store in cache
      * To Do: In future add function to send node command for RE-BIRTH message in case seq number or CID/alias not matched
      */
  async validateSpbDevSeq (topic, bodyMessage) {
    const subTopic = topic.split('/');
    const accountId = subTopic[1];
    const devID = subTopic[4];
    const eonID = subTopic[3];
    const redisSeqKey = accountId + '/' + eonID;
    try {
      if (subTopic[2] === 'NBIRTH') {
        if (bodyMessage.seq === 0) {
          const redisResult = await this.cache.setValue(redisSeqKey, 'seq', 0);
          if (redisResult !== null || redisResult !== undefined) {
            this.logger.debug('NBIRTH  message of eonid: ' + eonID + ' has right seq no. 0  and stored in redis ');
            return true;
          } else {
            this.logger.warn('Could not store birth seq value in redis with key: ' + redisSeqKey + ', this will effect seq no verification for data message');
            return false;
          }
        } else {
          this.logger.error('Sequence is not 0, so ignoring BIRTH message for eonID: ' + eonID + ', and seq no: ' + bodyMessage.seq);
          return false;
        }
      } else if (subTopic[2] === 'DDATA' || subTopic[2] === 'DBIRTH' || subTopic[2] === 'DDEATH' || subTopic[2] === 'NDATA') {
        let redisSeq = await this.cache.getValue(redisSeqKey, 'seq');
        if (redisSeq === null || redisSeq === undefined) {
          this.logger.warn('Could not load seq value from redis for topic: ' + subTopic[2] + ' and dev :' + devID);
          return false;
        }
        if ((bodyMessage.seq > redisSeq && bodyMessage.seq <= 255) || (bodyMessage.seq === 0 && redisSeq === 255)) {
          redisSeq = bodyMessage.seq;
          const redisResult = await this.cache.setValue(redisSeqKey, 'seq', redisSeq);
          if (!redisResult) {
            this.logger.warn('Could not store seq value in redis, this will effect seq no verification for data message');
            return false;
          } else {
            this.logger.debug('Valid seq, Data Seq: ' + redisSeq + ' added for dev: ' + devID);
            return true;
          }
        } else {
          this.logger.error('Sequence is not more than previous seq number so ignoring message for devID: ' + devID + ', and seq no: ' + bodyMessage.seq);
          return false;
        }
      }
    } catch (err) {
      this.logger.error('ERROR in validating the SparkPlugB payload ' + err);
      return false;
    }
  };

  /**
   * @returns a promise resolved once every message this produced is in Kafka.
   *          The MQTT side withholds its acknowledgement until then.
   */
  createKafakaPubData (topic, bodyMessage) {
    /** * For forwarding sparkplugB data directly without kafka metrics format
        * @param ngsildKafkaProduce is set in the config file
        *  */
    const subTopic = topic.split('/');
    const devID = subTopic[4];
    const delivered = [];

    if (this.config.mqtt.sparkplug.spBKafkaProduce) {
      /* Validating each component of metric payload if they are valid or not
            * By verifying there existence in DB or cache
            */
      bodyMessage.metrics.forEach(item => {
        const kafkaMessage = item;
        if (subTopic[2] === 'NBIRTH' || subTopic[2] === 'DDATA' || subTopic[2] === 'DBIRTH') {
          const key = topic;
          const message = { key, value: JSON.stringify(kafkaMessage) };
          this.logger.debug('Selecting kafka message topic SparkplugB with spB format payload for data type: ' + subTopic[2]);
          delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.spBkafKaTopic));
          return true;
        }
      });
    }
    if (this.config.mqtt.sparkplug.ngsildKafkaProduce) {
      /* Validating each component of metric payload if they are valid or not
            * By verifying there existence in DB or cache
            */
      bodyMessage.metrics.forEach(item => {
        const kafkaMessage = item;
        if (subTopic[2] === 'NBIRTH' || subTopic[2] === 'DBIRTH') {
          this.logger.info('Received spB NBIRTH/DBIRTH message, ignoring currently kafka forward for SpBNGSI-LD topic');
          return true;
        } else if (subTopic[2] === 'DDATA') {
          /** Validating component id in the database to check for DDATA */
          const metricName = kafkaMessage.name.split('/');
          const metricType = metricName[0];
          const key = topic;
          let ngsiMappedKafkaMessage;
          if (metricType === 'Relationship') {
            ngsiMappedKafkaMessage = ngsildMapper.mapSpbRelationshipToKafka(devID, kafkaMessage);
            this.logger.debug(' Mapped SpB Relationship data to NGSI-LD relationship type:  ' + JSON.stringify(ngsiMappedKafkaMessage));
            const message = { key, value: JSON.stringify(ngsiMappedKafkaMessage) };
            delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.ngsildKafkaTopic));
          } else if (metricType === 'Property' || metricType === 'LiteralProperty') {
            ngsiMappedKafkaMessage = ngsildMapper.mapSpbPropertyToKafka(devID, kafkaMessage);
            this.logger.debug(' Mapped SpB Properties data to NGSI-LD properties type:  ' + JSON.stringify(ngsiMappedKafkaMessage));
            const message = { key, value: JSON.stringify(ngsiMappedKafkaMessage) };
            delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.ngsildKafkaTopic));
          } else if (metricType === 'IriProperty') {
            ngsiMappedKafkaMessage = ngsildMapper.mapSpbPropertyIriToKafka(devID, kafkaMessage);
            this.logger.debug(' Mapped SpB IriProperty data to NGSI-LD IRI type:  ' + JSON.stringify(ngsiMappedKafkaMessage));
            const message = { key, value: JSON.stringify(ngsiMappedKafkaMessage) };
            delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.ngsildKafkaTopic));
          } else if (metricType === 'JsonProperty') {
            ngsiMappedKafkaMessage = ngsildMapper.mapSpbPropertyJsonToKafka(devID, kafkaMessage);
            this.logger.debug(' Mapped SpB JsonProperty data to NGSI-LD IRI type:  ' + JSON.stringify(ngsiMappedKafkaMessage));
            const message = { key, value: JSON.stringify(ngsiMappedKafkaMessage) };
            delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.ngsildKafkaTopic));
          } else if (metricType === 'ListProperty') {
            ngsiMappedKafkaMessage = ngsildMapper.mapSpbPropertyListToKafka(devID, kafkaMessage);
            this.logger.debug(' Mapped SpB ListProperty data to NGSI-LD IRI type:  ' + JSON.stringify(ngsiMappedKafkaMessage));
            const message = { key, value: JSON.stringify(ngsiMappedKafkaMessage) };
            delivered.push(this.kafkaAggregator.addMessage(message, this.config.mqtt.sparkplug.ngsildKafkaTopic));
          } else {
            this.logger.debug(' Unable to create kafka message topic for SpBNGSI-LD topic for Metric Name: ' + kafkaMessage.name + " ,doesn't match NGSI-LD Name type: ");
          }
          return true;
        }
      });
    }
    return Promise.all(delivered);
  };

  /**
   * @returns a promise resolved once everything this message produced is in
   *          Kafka. The broker's acknowledgement waits on it, so every path
   *          that forwards nothing has to resolve rather than return undefined
   *          -- a path that never settles would wedge the MQTT queue.
   */
  processDataIngestion (topic, message) {
    /*  It will be checked if the ttl exist, if it exits the package need to be discarded
        */
    const subTopic = topic.split('/');
    if (subTopic[2] !== 'DDATA') {
      return Promise.resolve();
    }
    this.logger.debug('Data Submission Detected : ' + topic + ' Message: ' + JSON.stringify(message));
    if (Object.values(MESSAGE_TYPE.WITHSEQ).includes(subTopic[2])) {
      const validationResult = this.validator.validate(message, dataSchema.SPARKPLUGB);
      if (validationResult.errors.length > 0) {
        this.logger.warn('Schema rejected message! Message will be discarded: ' + JSON.stringify(message) + ' with validation result: ' + validationResult);
        return Promise.resolve();
      } else {
        /* Validating SpB seq number if it is alligned with previous or not
            *  To Do: If seq number is incorrect, send command to device for resend Birth Message
            */
        this.validateSpbDevSeq(topic, message).then(values => {
          if (values) {
            //          me.createKafakaPubData(topic,message);
            this.logger.debug('Valid SpB Seq Number, creating Kafka pub data ');
            //            return;
          }
        }).catch(function (err) {
          //      me.logger.warn("Could not send data to Kafka due to SpB Validity failure " + err);
          this.logger.warn('Invalid SpB Sequance number, still moving forward to create Kafka pub data ' + err);
          //        return null;
        });
        return this.createKafakaPubData(topic, message);
      }
    } else {
      this.logger.warn('Invalid SparkplugB topic');
    }
    return Promise.resolve();
  };

  connectTopics (context, callback) {
    this.broker.bind(this.topics_subscribe.sparkplugb_data_ingestion, this.processDataIngestion, context, callback);
    return true;
  };

  handshake () {
    if (this.broker) {
      this.broker.on('reconnect', function () {
        this.logger.debug('Reconnect topics');
        this.broker.unbind(this.topics_subscribe.sparkplugb_data_ingestion, function () {
          this.token = null;
          this.connectTopics();
          this.sessionObject = {};
        });
      });
    }
  };

  // setup channel to provide error feedback to device agent
  sendErrorOverChannel (topic, did, message) {
    const path = this.broker.buildPath(this.topics_publish.error, [topic, did]);
    this.broker.publish(path, message, null);
  };

  /**
    * @description It's bind to the MQTT topics
    * @param broker
    * @param context
    * @param callback called with no argument once the subscription is granted,
    *        or with the error if the broker connection or the SUBSCRIBE failed.
    *        Without it a failure to subscribe is only visible in the log.
    */
  bind (broker, context, callback) {
    this.broker = broker;
    this.handshake();
    this.connectTopics(context, callback);
  };
};
