/*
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

// test/SignInWatch.test.js

const { expect } = require('chai');
const sinon = require('sinon');
const SignInWatch = require('../lib/SignInWatch');

const DAY = 24 * 60 * 60;
const IDLE = 30 * DAY;

describe('SignInWatch', function () {
  let clock, logger, watch;

  beforeEach(function () {
    clock = sinon.useFakeTimers(Date.UTC(2027, 0, 1));
    logger = { warn: sinon.stub() };
    watch = new SignInWatch(logger);
  });

  afterEach(function () {
    clock.restore();
  });

  // refreshes every 5 minutes; secondsLeft() is what is left until the maximum
  function refreshFor (minutes, maximum, idle = IDLE) {
    const start = Date.now();
    for (let m = 0; m <= minutes; m += 5) {
      const left = maximum - (Date.now() - start) / 1000;
      watch.refreshed(Math.floor(Math.min(left, idle)));
      clock.tick(5 * 60 * 1000);
    }
  }

  it('warns with the date when the sign-in ends in less than 30 days', function () {
    refreshFor(10, 29 * DAY);
    expect(logger.warn.callCount).to.equal(1);
    expect(logger.warn.firstCall.args[0]).to.contain('2027-01-30').and.to.contain('Onboard the device again');
  });

  it('does not warn while the sign-in ends later than in 30 days', function () {
    refreshFor(60, 31 * DAY);
    refreshFor(60, 31 * DAY, 400 * DAY);
    expect(logger.warn.callCount).to.equal(0);
  });

  it('does not take a short idle limit, which each refresh moves on, for the end', function () {
    refreshFor(60, 300 * DAY, 10 * DAY);
    expect(logger.warn.callCount).to.equal(0);
  });

  it('warns once a day, not at each refresh', function () {
    refreshFor(2 * 24 * 60 - 5, 20 * DAY);
    expect(logger.warn.callCount).to.equal(2);
  });

  it('does not warn when the answer names no end', function () {
    watch.refreshed(0);
    watch.refreshed(undefined);
    watch.refreshed(0);
    expect(logger.warn.callCount).to.equal(0);
  });

  it('starts anew after the device was onboarded again', function () {
    refreshFor(10, 5 * DAY);
    refreshFor(60, 365 * DAY);
    expect(logger.warn.callCount).to.equal(1);
  });
});
