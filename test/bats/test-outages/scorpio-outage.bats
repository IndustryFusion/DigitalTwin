#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Scorpio is stopped while updates for it come in, and comes back: each of
# them is applied, in order.

load outage

SKIP=
RUN=$(date +%s)
ENTITIES=20

setup_file() { outage_setup_file; }
teardown_file() { outage_teardown_file; }
teardown() { outage_teardown; }

# updates <value>: one for each entity
updates() {
    local n
    for n in $(seq 1 "${ENTITIES}"); do
        jq -cn --arg id "urn:outage:updates:${RUN}:${n}" --argjson v "$1" '{op: "upsert", overwriteOrReplace: true, noForward: false,
            entities: [{id: $id, type: "https://example.com/Outage", "https://example.com/count": [{type: "Property", value: $v}]}]}' | sed 's/^/updates|/'
    done
}

# all_have <value>: every entity in Scorpio
all_have() {
    local n token value wrong=0
    token=$(user_token)
    for n in $(seq 1 "${ENTITIES}"); do
        value=$(curl -s --max-time 20 -H "Authorization: Bearer ${token}" -H 'Accept: application/ld+json' "${NGSILD_URL}/urn:outage:updates:${RUN}:${n}" \
            | jq -r '(."https://example.com/count" // {}) | if type == "array" then .[0] else . end | .value // "nothing"')
        [ "${value}" = "$1" ] || { echo "entity ${n} has ${value}"; wrong=1; }
    done
    return "${wrong}"
}

@test "every update arrives when Scorpio was stopped while it was sent" {
    $SKIP
    updates 1 | produce "${UPDATES_TOPIC}"
    wait_until 120 "the updates work before the outage" all_have 1
    stop_deployment "${SCORPIO}" "service=${SCORPIO}"
    updates 2 | produce "${UPDATES_TOPIC}"
    updates 3 | produce "${UPDATES_TOPIC}"
    # long enough for a bridge that drops what it can't deliver to have done so
    sleep 60
    start_deployment "${SCORPIO}" 420
    wait_until 600 "every entity has its last value" all_have 3
    for n in $(seq 1 "${ENTITIES}"); do ngsild DELETE "/urn:outage:updates:${RUN}:${n}"; done
}
