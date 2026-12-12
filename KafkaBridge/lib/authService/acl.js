/**
* Copyright (c) 2021 Intel Corporation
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

const Cache = require('../cache');
const Logger = require('../logger');

class Acl {
  constructor (config) {
    this.config = config;
    this.logger = new Logger(config);
    this.cache = new Cache(this.config);
  }

  async init () {
    this.cache.init();
  }

  async acl (req, res) {
    const { username, topic, clientid, action } = req.query;
    // A parameter given twice in the query arrives as an array, topic[x]=… as
    // an object: only strings are decided on. Each one is checked by name, so
    // that every later use of it is known to be a string.
    if (typeof username !== 'string' || typeof topic !== 'string' ||
        typeof clientid !== 'string' || typeof action !== 'string') {
      this.logger.warn('ACL request rejected: a parameter is missing or not a string');
      return res.status(200).json({ result: 'deny' });
    }
    if (username === this.config.mqtt.adminUsername) {
      // superuser
      this.logger.info('Superuser ACL accepted!');
      res.status(200).json({ result: 'allow' });
      return;
    }
    this.logger.debug('ACL request for username ' + username + ' and topic ' + topic);
    // allow all $SYS topics
    if (topic.startsWith('$SYS/')) {
      res.status(200).json({ result: 'allow' });
      return;
    }

    /* Check: Is accountId/username authorized to publish certain topic
         * ACL verification for SparkplugB message type
        */
    const splitTopic = topic.split('/');
    if (splitTopic[0] === 'spBv1.0') {
      const spBAccountId = splitTopic[1];
      const gateway = splitTopic[3];
      const command = splitTopic[2];
      const spBdevId = splitTopic[4];
      const spBAclKey = spBAccountId + '/' + spBdevId;
      let allowed = await this.cache.getValue(spBAclKey, 'acl');
      if (allowed === undefined && spBdevId === '' && command === 'NBIRTH') { // if it is a NBIRTH command check if gatewayid is permitted for this session
        allowed = await this.cache.getValue(spBAccountId + '/' + gateway, 'acl');
        if (allowed === undefined) {
          this.logger.warn('Gateway id not permitted for this token/session. Use a token which has device_id==gateway_id.');
        }
      }
      if (allowed !== undefined && allowed === clientid) {
        return res.status(200).json({ result: 'allow' });
      }
      if (action === 'subscribe') {
        const factoryRealm = await this.cache.getValue(`_factory_reader/${clientid}`, 'realm');
        if (factoryRealm !== undefined && factoryRealm === spBAccountId) {
          return res.status(200).json({ result: 'allow' });
        }
      }
      this.logger.info('Connection rejected for realm ' + spBAccountId + ' and device ' + spBdevId);
      return res.status(200).json({ result: 'deny' });
    } else {
      if (action === 'subscribe' || action === 'publish') {
        const factoryRealm = await this.cache.getValue(`_factory_reader/${clientid}`, 'realm');
        if (factoryRealm !== undefined && this.isNotificationTopic(topic, factoryRealm)) {
          return res.status(200).json({ result: 'allow' });
        }
      }
      this.logger.warn('Topic not permitted: ' + topic);
      return res.status(200).json({ result: 'deny' });
    }
  }

  /*
   * The topics of NGSI-LD subscription notifications, the only topics outside
   * the Sparkplug namespace that a client with a Factory-* token may use, for
   * subscribe and publish (Scorpio publishes a notification with the token of
   * the subscription): notifications/<the token's realm>/<one or more levels>.
   * Wildcards are allowed only below the realm. During XANA's move to that
   * prefix, the legacy prefixes (mqtt.legacyNotificationTopicPrefixes, default
   * xana/explorer/) are allowed too, but only for a topic without wildcards,
   * since they carry no realm. See README.md, "MQTT topics".
   */
  isNotificationTopic (topic, realm) {
    // decided on strings only, whoever calls it
    if (typeof topic !== 'string' || typeof realm !== 'string') {
      return false;
    }
    const prefix = this.config.mqtt.notificationTopicPrefix || 'notifications';
    const levels = topic.split('/');
    if (levels.length >= 3 && levels[0] === prefix && levels[1] === realm &&
        levels.slice(2).every(level => level !== '')) {
      return true;
    }
    const legacy = this.config.mqtt.legacyNotificationTopicPrefixes || ['xana/explorer/'];
    return legacy.some(legacyPrefix => legacyPrefix !== '' && topic.startsWith(legacyPrefix) &&
      topic.length > legacyPrefix.length && !/[#+]/.test(topic) && !topic.includes('//'));
  }
}

module.exports = Acl;
