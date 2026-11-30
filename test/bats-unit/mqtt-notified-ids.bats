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
# notified_ids of the MQTT subscription suite (test/bats/test-scorpio/test-scorpio-mqtt-subscriptions.bats, #1222):
# the ids of the entities notified with a state. jq stopped at the first message without body.data, or with state as
# an array of instances, and ignored every message after it, so the suite failed although its notifications came.

SUITE="${BATS_TEST_DIRNAME}/../bats/test-scorpio/test-scorpio-mqtt-subscriptions.bats"
STATE='https://industry-fusion.com/types/v0.9/state'

setup() {
    WORK="$(mktemp -d)"
    # the function as the suite has it, from its definition to its closing brace
    awk '/^notified_ids\(\) \{/{grab=1} grab {print} grab && /^\}/{exit}' "${SUITE}" > "${WORK}/notified_ids.bash"
    # shellcheck disable=SC1091
    . "${WORK}/notified_ids.bash"
}

teardown() {
    rm -rf "${WORK}"
}

message() {  # message <id> <state JSON>: an MQTT notification of one entity
    printf '{"body":{"data":[{"id":"%s","%s":%s}]}}\n' "$1" "${STATE}" "$2"
}

@test "the function is the suite's" {
    grep -q 'body.data\[\]?' "${WORK}/notified_ids.bash"
}

@test "a message without body.data before a matching one still yields the matching id" {
    {
        echo '{"body":{"type":"Notification"}}'
        echo '{"metadata":[]}'
        message urn:cutter:1 '{"type":"Property","value":"on"}'
    } > "${WORK}/messages"
    run notified_ids "${WORK}/messages" on
    [ "${status}" -eq 0 ]
    [ "${output}" = "urn:cutter:1" ]
}

@test "state as an array of instances yields the id when one of them matches" {
    message urn:cutter:2 '[{"type":"Property","value":"off","datasetId":"a"},{"type":"Property","value":"on","datasetId":"b"}]' \
        > "${WORK}/messages"
    message urn:cutter:3 '[{"type":"Property","value":"off"}]' >> "${WORK}/messages"
    run notified_ids "${WORK}/messages" on
    [ "${output}" = "urn:cutter:2" ]
}

@test "one instance, a state that doesn't match, and an entity without state" {
    {
        message urn:cutter:1 '{"type":"Property","value":"on"}'
        message urn:cutter:4 '{"type":"Property","value":"off"}'
        echo '{"body":{"data":[{"id":"urn:cutter:5"}]}}'
        message urn:cutter:1 '{"type":"Property","value":"on"}'
    } > "${WORK}/messages"
    run notified_ids "${WORK}/messages" on
    [ "${output}" = "urn:cutter:1" ]
}
