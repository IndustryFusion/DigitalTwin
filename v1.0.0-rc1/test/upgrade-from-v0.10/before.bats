#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# On v0.10, before the upgrade (test.sh): what after.bats expects to find.
# The last test stops Kafka Connect and changes data meanwhile, so that the
# upgrade starts Connect 3.1.3 on the offsets Debezium 1.8.1 left.

load upgrade

setup_file() {
    : > "${STATE}"
    start_tools
}

@test "v0.10: the realm user signs in, and its password is remembered" {
    remember password "$(user_password)"
    token=$(user_token)
    [ -n "${token}" ]
}

@test "v0.10: a device is onboarded" {
    run device_token "${DEVICE}" "${DEVICE}-gateway"
    [ "${status}" -eq 0 ]
    [ -n "${output}" ]
}

@test "v0.10: entities are in Scorpio and their attributes in the history" {
    [ "$(ngsild POST "" "$(entity "${KEPT}" 1)")" = 201 ]
    [ "$(ngsild POST "" "$(entity "${GONE}" 1)")" = 201 ]
    wait_until 300 "both are in the history" both_in_history
}

both_in_history() {
    [ "$(history "${KEPT}")" = 1 ] && [ "$(history "${GONE}")" = 1 ]
}

@test "v0.10: while Kafka Connect is down an entity is deleted and another changed twice" {
    remember connect_down_offset "$(topic_end "${ATTRIBUTES_TOPIC}")"
    connect_replicas 0
    wait_until 300 "Kafka Connect is gone" no_connect_pod
    [ "$(ngsild DELETE "/${GONE}")" = 204 ]
    [ "$(ngsild PATCH "/${KEPT}/attrs" '{"https://example.com/count":{"type":"Property","value":2}}')" = 204 ]
    sleep 2
    [ "$(ngsild PATCH "/${KEPT}/attrs" '{"https://example.com/count":{"type":"Property","value":3}}')" = 204 ]
    # the upgrade's helmfile sync brings Connect back, now with Debezium 3.1.3
}
