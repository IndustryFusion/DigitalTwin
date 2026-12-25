/**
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
'use strict';

/**
 * What a bridge throws when it could not pass a record on because the other
 * side can't be reached. eachMessage lets it through, so that kafkajs doesn't
 * commit the record and hands it over again, before any later record of its
 * partition: nothing is lost, and the order stays. Every other error is the
 * record's own: it is logged and dropped, or it would block the topic.
 */
module.exports = class NotDeliveredError extends Error {
  constructor (what, cause) {
    super(`${what}: ${cause}`);
    this.name = 'NotDeliveredError';
  }
};
