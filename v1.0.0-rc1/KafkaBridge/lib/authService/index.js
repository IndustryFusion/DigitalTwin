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

const express = require('express');
const rateLimit = require('express-rate-limit');
const Authenticate = require('./authenticate');
const Acl = require('./acl');
const app = express();
const Logger = require('../logger.js');

// The limiter is against guessing: it counts the REFUSED logins of one MQTT username (#1232). Keyed by the client
// IP, as before, it was one budget for every MQTT login of the platform, since all requests come from the MQTT
// broker: a client logging in again and again (Scorpio, once per notification while refused) used it up for all
// devices, and refused logins kept it used up under load. A login that is allowed never counts, so valid clients
// are never throttled; guessing on one username still is, and other usernames are not affected. A request without
// a username counts per IP. `max` is the refused logins of one username per window. Config:
// mqtt.authRateLimit.{windowMs,max}; the environment variables MQTT_AUTH_RATE_LIMIT_WINDOW_MS and
// MQTT_AUTH_RATE_LIMIT_MAX override it.
const DEFAULT_AUTH_RATE_LIMIT = { windowMs: 15 * 60 * 1000, max: 100 };

const positiveInteger = function (value) {
  const number = Number(value);
  return Number.isInteger(number) && number > 0 ? number : undefined;
};

const authRateLimitOptions = function (config, env) {
  const configured = (config && config.mqtt && config.mqtt.authRateLimit) || {};
  const environment = env || {};
  return {
    windowMs: positiveInteger(environment.MQTT_AUTH_RATE_LIMIT_WINDOW_MS) ||
      positiveInteger(configured.windowMs) || DEFAULT_AUTH_RATE_LIMIT.windowMs,
    max: positiveInteger(environment.MQTT_AUTH_RATE_LIMIT_MAX) ||
      positiveInteger(configured.max) || DEFAULT_AUTH_RATE_LIMIT.max
  };
};

const authRateLimitKey = function (req) {
  const username = req.body && req.body.username;
  return typeof username === 'string' && username !== '' ? `user:${username}` : `ip:${req.ip}`;
};

// The /auth limiter: needs the parsed body (express.json/urlencoded) before it, and a handler wrapped by
// authHandler, which records the answer. A refused login is HTTP 200 with result 'deny', so the status alone
// cannot tell it from an allowed one.
const createAuthLimiter = function (config, env) {
  return rateLimit({
    ...authRateLimitOptions(config, env),
    keyGenerator: authRateLimitKey,
    skipSuccessfulRequests: true,
    requestWasSuccessful: (req, res) => res.locals.authResult === 'allow'
  });
};

// authenticate(req, res) with its answer's result in res.locals.authResult
const authHandler = function (authenticate) {
  return (req, res) => {
    const json = res.json.bind(res);
    res.json = (body) => {
      res.locals.authResult = body && body.result;
      return json(body);
    };
    return authenticate(req, res);
  };
};

const init = async function (conf) {
  const log = Logger(conf);
  const auth = new Authenticate(conf, log);
  await auth.initialize();
  const acl = new Acl(conf, log);
  await acl.init();
  const config = conf;
  app.use(express.json());
  app.use(express.urlencoded({ extended: false }));

  const limit = authRateLimitOptions(config, process.env);
  log.info(`Auth rate limit: ${limit.max} refused logins per ${limit.windowMs} ms and MQTT username`);
  const authLimiter = createAuthLimiter(config, process.env);

  app.post('/auth', authLimiter, authHandler((req, res) => auth.authenticate(req, res)));

  app.get('/acl', (req, res) => {
    acl.acl(req, res);
  });
  app.get('/v1/api/health', (req, res) => {
    res.sendStatus(200);
  });

  // Resolve on 'listening', not on the call: the caller declares readiness off
  // the back of this promise, and a pod that is Ready before its socket accepts
  // sends EMQX's auth callbacks to a closed port. A failed bind (port taken)
  // rejects here instead of surfacing as an unhandled 'error' event.
  return new Promise((resolve, reject) => {
    const server = app.listen(config.mqtt.authServicePort, () => {
      console.log(`Auth/ACL Service started and listening on port ${config.mqtt.authServicePort}`);
      resolve(server);
    });
    server.once('error', reject);
  });
};
module.exports.init = init;
module.exports.authRateLimitOptions = authRateLimitOptions;
module.exports.createAuthLimiter = createAuthLimiter;
module.exports.authHandler = authHandler;
