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

// The first repeat that is worth a line of its own; the next lines follow at
// twice, four times ... as many, since an outage can last for hours.
const FIRST = 5;

/**
 * Says in the log when the same record keeps coming back, with its offset.
 * That is normal while the other side can't be reached. When everything else
 * works, the record itself is the cause, e.g. one at which the context broker
 * closes the connection: nothing tells the two apart for sure, so the record
 * is never dropped, and an operator can skip it by its offset.
 */
module.exports = function RepeatedRecord (logger) {
  let current;
  let times = 0;
  let since;
  let next = FIRST;

  this.note = function (topic, partition, offset) {
    const record = `${topic}/${partition} offset ${offset}`;
    if (record !== current) {
      current = record;
      times = 0;
      since = new Date().toISOString();
      next = FIRST;
    }
    times++;
    if (times === next) {
      next *= 2;
      logger.error(`The same record keeps coming: ${record}, ${times} times since ${since}. ` +
        'The records behind it wait. If the other side works, the record itself is the cause.');
    }
  };
};
