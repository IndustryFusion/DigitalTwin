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

const DAY = 24 * 60 * 60 * 1000;
const WARN_BEFORE = 30 * DAY;

/**
 * Warns before the device's sign-in ends for good. Keycloak counts the maximum of
 * an offline session from the onboarding, and no refresh extends it.
 *
 * Each refresh says in how many seconds the refresh token ends. That is the nearer
 * of two ends: the idle limit, which every refresh moves on, and the maximum, which
 * stays where it is. So only an end that did not move since the last refresh is the
 * end of the sign-in.
 */
class SignInWatch {
  constructor (logger) {
    this.logger = logger;
    this.last = null;
    this.warnedAt = null;
  }

  /** @param {number} expiresIn refresh_expires_in of a token answer; 0 or missing without an end */
  refreshed (expiresIn) {
    const now = Date.now();
    if (!(expiresIn > 0)) {
      this.last = null;
      return;
    }
    const end = now + expiresIn * 1000;
    const last = this.last;
    this.last = { now, end };
    if (last === null || end - last.end >= (now - last.now) / 2) {
      return;
    }
    if (end - now < WARN_BEFORE && (this.warnedAt === null || now - this.warnedAt >= DAY)) {
      this.warnedAt = now;
      this.logger.warn('The sign-in of this device ends on ' + new Date(end).toISOString() +
        '. Onboard the device again before then (NgsildAgent/README.md, Onboarding).');
    }
  }
}

module.exports = SignInWatch;
