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
# After the upgrade from v0.10 (test.sh): what before.bats left is still
# there, the changes made while Kafka Connect was down arrived, and the
# upgraded parts run their new versions. Keycloak's users and clients, and
# the validation with its alerts, are tested by their own suites, which
# test.sh runs after this one.

load upgrade

setup_file() { start_tools; }

@test "the realm user signs in with the password it had on v0.10" {
    [ "$(user_password)" = "$(recall password)" ]
    token=$(user_token)
    [ -n "${token}" ]
}

@test "a device is onboarded as on v0.10" {
    run device_token "${DEVICE}" "${DEVICE}-gateway"
    [ "${status}" -eq 0 ]
    [ -n "${output}" ]
}

@test "both Debezium connectors run on Debezium 3.1.3, each task RUNNING" {
    wait_until 600 "the Debezium connectors run" connectors_run
    image=$(k get pods -l app.kubernetes.io/instance=kafka-connect -o jsonpath='{.items[0].spec.containers[0].image}')
    echo "Kafka Connect: ${image}"
    [[ "${image}" == *"debezium-postgresql-connector:"* ]]
    k exec "$(k get pods -l app.kubernetes.io/instance=kafka-connect -o name | head -1)" -- \
        sh -c 'ls /opt/kafka/plugins/debezium-connector-postgres/ | grep -q "debezium-connector-postgres-3.1.3"'
}

# seen: the values of the two entities' attribute since Connect stopped, in order, or "deleted"
seen() {
    records_since "${ATTRIBUTES_TOPIC}" "$(recall connect_down_offset)" | jq -r --arg a "${GONE}" --arg b "${KEPT}" \
        'select(type == "object" and (.entityId == $a or .entityId == $b)) | .entityId + " " + (if .deleted then "deleted" else (.attributeValue | tostring) end)' 2>/dev/null
}

arrived() {
    local s
    s=$(seen)
    echo "${s}"
    grep -qx "${GONE} deleted" <<<"${s}" && grep -qx "${KEPT} 2" <<<"${s}" && grep -qx "${KEPT} 3" <<<"${s}"
}

@test "the deletion and both values made while Connect was down reach the topic and the history" {
    wait_until 900 "the changes made while Connect was down arrived" arrived
    wait_until 300 "the history has them" history_has_them
    # Where Debezium 3.1.3 took them from, for the record: 1.8.1's stored offset, or the slot itself
    k logs -l app.kubernetes.io/instance=kafka-connect --tail=-1 2>/dev/null \
        | grep -E "Found previous partition offset|previous offset|No previous offset|Starting streaming from|streaming from LSN" | head -6 >&3 || true
}

history_has_them() {
    echo "kept: $(history "${KEPT}"), gone: $(history "${GONE}")"
    [ "$(history "${KEPT}")" = "1,2,3" ] && [[ "$(history "${GONE}")" == *deleted ]]
}

@test "an entity created, changed and deleted after the upgrade reaches the history" {
    [ "$(ngsild POST "" "$(entity "${LATE}" 1)")" = 201 ]
    sleep 2
    [ "$(ngsild PATCH "/${LATE}/attrs" '{"https://example.com/count":{"type":"Property","value":2}}')" = 204 ]
    sleep 2
    [ "$(ngsild DELETE "/${LATE}")" = 204 ]
    wait_until 300 "the history has the three changes" late_history
}

late_history() {
    echo "late: $(history "${LATE}")"
    [ "$(history "${LATE}")" = "1,2,deleted" ]
}

@test "iff.rdf belongs to the release and is compacted" {
    run k get kafkatopic iff.rdf -o json
    [ "${status}" -eq 0 ]
    [ "$(jq -r '.metadata.annotations."meta.helm.sh/release-name" // empty' <<<"${output}")" != "" ]
    # compact,delete with retention.ms -1, as the kafka chart says, and applied by Strimzi to the
    # topic v0.10's broker created on the first write; the broker's own view is checked by
    # make test-flink-e2e (test-shacl-flink-resync)
    [ "$(jq -r '.spec.config."cleanup.policy"' <<<"${output}")" = compact,delete ]
    [ "$(jq -r '.spec.config."retention.ms"' <<<"${output}")" = -1 ]
    [ "$(jq -r '.status.conditions[]? | select(.type == "Ready") | .status' <<<"${output}")" = True ]
}

# This checkout's images are in the local registry, v0.10's came from Docker Hub: main's .env may
# still name the same tag as the release, so the registry tells them apart.
@test "the Flink operator runs this checkout's image, and Core Services runs" {
    tag=$(sed -n 's/^DOCKER_TAG=//p' "${BATS_TEST_DIRNAME}/../../.env")
    image=$(k get deployment flink-kubernetes-operator -o jsonpath='{.spec.template.spec.containers[0].image}')
    echo "Flink operator: ${image}"
    [ "${image}" = "k3d-iff.localhost:12345/ibn40/flink-operator:${tag}" ]
    [ "$(k get flinksessionjob core-services-job -o jsonpath='{.status.jobStatus.state}')" = RUNNING ]
}
