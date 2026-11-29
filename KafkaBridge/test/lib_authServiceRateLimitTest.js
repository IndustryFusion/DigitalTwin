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
/* global describe it afterEach fetch */
'use strict';

const assert = require('chai').assert;
const express = require('express');
const { authRateLimitOptions, createAuthLimiter, authHandler } = require('../lib/authService/index.js');

// An /auth endpoint as the auth service has it, with a stand-in authentication: password 'valid' is allowed
const startAuthService = function (max) {
  const app = express();
  app.use(express.json());
  app.post('/auth', createAuthLimiter({ mqtt: { authRateLimit: { max, windowMs: 60000 } } }, {}),
    authHandler((req, res) => res.status(200).json({ result: req.body.password === 'valid' ? 'allow' : 'deny' })));
  return new Promise((resolve) => {
    const server = app.listen(0, '127.0.0.1', () => resolve(server));
  });
};

const login = async function (server, body) {
  const response = await fetch(`http://127.0.0.1:${server.address().port}/auth`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });
  // the rate limiter answers in text, the authentication in JSON
  return { status: response.status, result: response.status === 200 ? (await response.json()).result : undefined };
};

const loginTimes = async function (server, body, times) {
  const answers = [];
  for (let i = 0; i < times; i++) {
    answers.push(await login(server, body));
  }
  return answers;
};

describe('authService rate limit of the logins (#1232)', function () {
  let server;
  afterEach(function () {
    server.close();
  });

  it('never throttles allowed logins, also of one username far over max', async function () {
    server = await startAuthService(3);
    const answers = await loginTimes(server, { username: 'scorpio', password: 'valid', clientid: 'x' }, 20);
    assert.deepEqual(answers.map(a => a.result), Array(20).fill('allow'));
  });

  it('refuses a username with 429 once its refused logins pass max', async function () {
    server = await startAuthService(3);
    const answers = await loginTimes(server, { username: 'guessed', password: 'wrong' }, 5);
    assert.deepEqual(answers.map(a => a.status), [200, 200, 200, 429, 429]);
    assert.deepEqual(answers.slice(0, 3).map(a => a.result), ['deny', 'deny', 'deny']);
    // even the right password is throttled now, until the window ends
    assert.equal((await login(server, { username: 'guessed', password: 'valid' })).status, 429);
  });

  it('keeps every other username out of the throttled one\'s count, though all come from one IP', async function () {
    server = await startAuthService(3);
    await loginTimes(server, { username: 'guessed', password: 'wrong' }, 5);
    assert.deepEqual(await login(server, { username: 'device-1', password: 'valid' }), { status: 200, result: 'allow' });
    assert.deepEqual(await login(server, { username: 'device-2', password: 'wrong' }), { status: 200, result: 'deny' });
  });

  it('counts a request without a username per IP', async function () {
    server = await startAuthService(2);
    const answers = await loginTimes(server, { password: 'wrong' }, 3);
    assert.deepEqual(answers.map(a => a.status), [200, 200, 429]);
    assert.equal((await login(server, { username: 'device-1', password: 'valid' })).status, 200);
  });
});

describe('authService rate limit', function () {
  it('keeps 100 logins per 15 minutes by default', function () {
    assert.deepEqual(authRateLimitOptions({ mqtt: {} }, {}), { windowMs: 900000, max: 100 });
    assert.deepEqual(authRateLimitOptions(undefined, undefined), { windowMs: 900000, max: 100 });
  });
  it('takes the limit from the config', function () {
    const config = { mqtt: { authRateLimit: { windowMs: 60000, max: 5000 } } };
    assert.deepEqual(authRateLimitOptions(config, {}), { windowMs: 60000, max: 5000 });
  });
  it('lets the environment override the config', function () {
    const config = { mqtt: { authRateLimit: { windowMs: 60000, max: 5000 } } };
    const env = { MQTT_AUTH_RATE_LIMIT_MAX: '100000', MQTT_AUTH_RATE_LIMIT_WINDOW_MS: '1000' };
    assert.deepEqual(authRateLimitOptions(config, env), { windowMs: 1000, max: 100000 });
  });
  it('ignores values which are not positive integers', function () {
    const env = { MQTT_AUTH_RATE_LIMIT_MAX: 'many', MQTT_AUTH_RATE_LIMIT_WINDOW_MS: '-1' };
    const config = { mqtt: { authRateLimit: { max: 0 } } };
    assert.deepEqual(authRateLimitOptions(config, env), { windowMs: 900000, max: 100 });
  });
});
