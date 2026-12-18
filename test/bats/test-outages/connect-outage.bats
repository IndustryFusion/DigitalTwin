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
# Kafka Connect is down while an entity is deleted and another changed twice
# in Scorpio (openspec gh-1518-connect-keeps-deletions). After it is back, the
# deletion and both values reach the attributes topic and the history; with
# Debezium's "always" the deletion and the first value were lost.

load outage

SKIP=
RUN=$(date +%s)
GONE="urn:outage:connect-gone:${RUN}"
KEPT="urn:outage:connect-kept:${RUN}"

setup_file() { outage_setup_file; }
teardown_file() { outage_teardown_file; }
teardown() {
    k patch kafkaconnect kafka-connect --type merge -p '{"spec":{"replicas":1}}' || true
    outage_teardown
}

entity() { # <id> <value>
    jq -cn --arg id "$1" --argjson v "$2" '{id: $id, type: "https://example.com/Outage", "https://example.com/count": {type: "Property", value: $v}}'
}

no_connect_pod() { no_pods -l app.kubernetes.io/instance=kafka-connect; }

# seen <offset>: per entity of this test the values its attribute got, in order, or "deleted"
seen() {
    records_since "${ATTRIBUTES_TOPIC}" "$1" | jq -r --arg a "${GONE}" --arg b "${KEPT}" \
        'select(type == "object" and (.entityId == $a or .entityId == $b)) | .entityId + " " + (if .deleted then "deleted" else (.attributeValue | tostring) end)' 2>/dev/null
}

both_there() { # <offset>
    [ "$(seen "$1" | wc -l)" -ge 2 ]
}

arrived() { # <offset>
    local s
    s=$(seen "$1")
    echo "${s}"
    grep -qx "${GONE} deleted" <<<"${s}" && grep -qx "${KEPT} 2" <<<"${s}" && grep -qx "${KEPT} 3" <<<"${s}"
}

# heartbeat_age <database>: seconds since the connector of that database last
# updated its heartbeat row
heartbeat_age() {
    k exec "${DATABASE}-0" -c postgres -- psql -U postgres -d "$1" -v ON_ERROR_STOP=1 -Atc \
        "SELECT floor(extract(epoch FROM now() - at)) FROM public.debezium_heartbeat WHERE id = 1"
}

heartbeats_fresh() {
    local scorpio knowledge
    scorpio=$(heartbeat_age ngb) && knowledge=$(heartbeat_age flink) || return 1
    echo "the heartbeat rows were updated ${scorpio} s and ${knowledge} s ago"
    [ "${scorpio}" -lt 30 ] && [ "${knowledge}" -lt 30 ]
}

# The Job created both tables, and the connectors may update them: their rows
# are fresh, and the Connect log has no failed heartbeat (a missing table is
# 42P01, a missing right 42501).
@test "both connectors keep their heartbeat row fresh, in Scorpio's database and in the knowledge's" {
    $SKIP
    wait_until 120 "both heartbeat rows are fresh" heartbeats_fresh
    run k logs -l app.kubernetes.io/instance=kafka-connect --since=5m
    [ "${status}" -eq 0 ]
    logs="${output}"
    run grep -c "Could not execute heartbeat action" <<<"${logs}"
    echo "failed heartbeats in the last 5 min: ${output}"
    [ "${output}" = 0 ]
}

@test "an entity deleted and another changed while Kafka Connect is down reach the topic and the history afterwards" {
    $SKIP
    start=$(topic_end "${ATTRIBUTES_TOPIC}")
    [ "$(ngsild POST "" "$(entity "${GONE}" 1)")" = 201 ]
    [ "$(ngsild POST "" "$(entity "${KEPT}" 1)")" = 201 ]
    wait_until 120 "both entities are in the attributes topic" both_there "${start}"
    k patch kafkaconnect kafka-connect --type merge -p '{"spec":{"replicas":0}}'
    wait_until 300 "Kafka Connect is gone" no_connect_pod
    [ "$(ngsild DELETE "/${GONE}")" = 204 ]
    [ "$(ngsild PATCH "/${KEPT}/attrs" '{"https://example.com/count":{"type":"Property","value":2}}')" = 204 ]
    sleep 2
    [ "$(ngsild PATCH "/${KEPT}/attrs" '{"https://example.com/count":{"type":"Property","value":3}}')" = 204 ]
    k patch kafkaconnect kafka-connect --type merge -p '{"spec":{"replicas":1}}'
    wait_until 600 "the deletion and both values arrived after the restart" arrived "${start}"
    [ "$(sql "SELECT count(*) FROM attributes WHERE \"entityId\" = '${GONE}' AND deleted")" -ge 1 ]
    [ "$(sql "SELECT string_agg(value, ',' ORDER BY \"observedAt\") FROM attributes WHERE \"entityId\" = '${KEPT}'")" = "1,2,3" ]
    ngsild DELETE "/${KEPT}"
}
