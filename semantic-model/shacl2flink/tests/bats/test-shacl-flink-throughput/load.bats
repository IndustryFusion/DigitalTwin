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
# A short throughput smoke test of the high-throughput profile: RATE attribute
# records per second for DURATION seconds go straight into
# iff.ngsild.attributes (tools/inject_attributes.py, through kafkacat), each
# changing the hasE2ERange of one of COUNT E2ERangeMachines of tests/e2e-kms.
# Afterwards the job's reader of the topic must catch up with its end within
# DRAIN_TIMEOUT seconds, and a violation published after the load must reach
# iff.alerts.bulk: the records were not only read but validated.
#
# The backlog is the topic's last offset minus the offset of the last record
# the job's source handed on (its KafkaSourceReader currentOffset metric).
#
# Driven by `make test-flink-throughput-e2e`, after profile.bats and
# test-shacl-flink-scorpio-e2e, on the e2e KMS that target deployed. It is a
# smoke test, not a benchmark: a hosted runner shares 4 vCPU between the
# whole platform and the load.

DEBUG=${DEBUG:-false}          # true: kubefwd is already up
NAMESPACE=${NAMESPACE:-iff}
KAFKA_BOOTSTRAP=my-cluster-kafka-bootstrap:9092
# kafka_tail: the last records of a topic, also after retention
load "../lib/kafka"
load "../lib/kubefwd"
# start_sampler, stop_sampler: the backlog and memory lines during the load
load "sampler"
ENTITY_TOPIC=iff.ngsild.entities
ATTRIBUTES_TOPIC=iff.ngsild.attributes
BULK_ALERTS_TOPIC=iff.alerts.bulk
STATEMENTSET=shacl-validation
KUBECTL_LIMIT=${KUBECTL_LIMIT:-60}
KAFKA_POD=my-cluster-nodes-0
# a publish that the broker does not take ends after this many seconds; the load's
# own publish gets its duration on top (#1299)
PUBLISH_LIMIT=${PUBLISH_LIMIT:-120}

RATE=${RATE:-400}
DURATION=${DURATION:-120}
COUNT=${COUNT:-200}
DRAIN_TIMEOUT=${DRAIN_TIMEOUT:-180}
# the marker's alert, once the backlog is read
ALERT_TIMEOUT=${ALERT_TIMEOUT:-60}
INJECT="${BATS_TEST_DIRNAME}/../../../tools/inject_attributes.py"

E2E=https://industryfusion.github.io/contexts/example/v0/base_entities
RANGE_TYPE=${E2E}/E2ERangeMachine
RANGE_PROP=${E2E}/hasE2ERange
# One id for the file: bats sources it again for every test.
RUN_ID=${THROUGHPUT_RUN_ID:-$(date +%s)}
PREFIX="urn:e2e-throughput:${RUN_ID}:"
MARKER="urn:e2e-throughput-marker:${RUN_ID}"
export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-1200}

setup_file() {
    export THROUGHPUT_RUN_ID="${RUN_ID}"
    kubefwd_kafka_start
}

setup() {
    export SAMPLER_PIDFILE="${BATS_FILE_TMPDIR}/sampler.pid" SAMPLER_TAG=throughput-load
}

# a failed test must not leave the sampler running: bats would wait for it (#1299)
teardown() {
    stop_sampler
}

teardown_file() {
    kubefwd_kafka_stop
}

k() {
    timeout "${KUBECTL_LIMIT}" kubectl -n "${NAMESPACE}" "$@"
}

progress() {  # a line in the CI log as it happens, findable by its tag
    echo "# [throughput-load] $(date -u +%H:%M:%S) $*" >&3
}

flink_get() {
    local jm
    jm=$(k get pods -l component=jobmanager -o jsonpath='{.items[0].metadata.name}') || return 1
    k exec "${jm}" -c flink-main-container -- curl -s -g -m 10 "http://localhost:8081$1"
}

job_id() {
    k get beamsqlstatementset "${STATEMENTSET}" -o jsonpath='{.status.job_id}'
}

# read_offset <job>: the offset of the last record of iff.ngsild.attributes
# that the job's slowest reader of it handed on, -1 before one did
read_offset() {
    local vertex ids value lowest=""
    for vertex in $(flink_get "/jobs/$1" | jq -r '.vertices[].id'); do
        ids=$(flink_get "/jobs/$1/vertices/${vertex}/metrics" \
            | jq -r '[.[].id | select(test("KafkaSourceReader\\.topic\\.iff_ngsild_attributes\\.partition\\.[0-9]+\\.currentOffset$"))] | join(",")')
        [ -n "${ids}" ] || continue
        value=$(flink_get "/jobs/$1/vertices/${vertex}/metrics?get=${ids}" \
            | jq -r '[.[].value | tonumber] | max')
        if [ -z "${lowest}" ] || [ "${value}" -lt "${lowest}" ]; then lowest=${value}; fi
    done
    echo "${lowest:--1}"
}

last_offset() {  # the offset of the topic's last record
    kafka_tail "${ATTRIBUTES_TOPIC}" 1 -f '%o\n' | tail -1
}

backlog() {  # backlog <job>: records of the topic the job has not handed on
    local last read
    last=$(last_offset)
    read=$(read_offset "$1")
    [ -n "${last}" ] || return 1
    echo $(( last - read ))
}

# alerts_end: the offset the next record of iff.alerts.bulk gets, 0 when that
# cannot be read (reading from 0 only reads more). Taken before the marker is
# published, so the marker's alert is at or after it.
alerts_end() {
    local last
    last=$(kafka_tail "${BULK_ALERTS_TOPIC}" 1 -f '%o\n' 2>/dev/null | tail -1)
    [[ "${last}" =~ ^[0-9]+$ ]] && echo $(( last + 1 )) || echo 0
}

# marker_alerted <offset>: whether iff.alerts.bulk holds the marker's XONE
# alert at or after offset. Each call reads the topic anew from there, so a
# connection to the broker that is slow to come up (kubefwd under load) only
# delays the answer; a consumer started at the topic's end could miss it.
marker_alerted() {
    timeout "${KAFKA_TAIL_TIMEOUT:-30}" kafkacat -C -t "${BULK_ALERTS_TOPIC}" -b "${KAFKA_BOOTSTRAP}" -o "$1" -e \
        -X auto.offset.reset=earliest -f '%k;%s\n' 2>/dev/null \
        | awk -F';' -v r="${MARKER}" 'index($0,r) && index($0,"XoneConstraintComponent") && $2!="" {f=1} END {exit !f}'
}

publish() {  # publish <topic> [seconds]: the records on stdin, within PUBLISH_LIMIT (or the seconds given)
    timeout "${2:-${PUBLISH_LIMIT}}" kafkacat -P -t "$1" -b "${KAFKA_BOOTSTRAP}"
}

# memory: the broker's memory and restarts and the runner's memory, so that a stall
# shows whether either ran short (#1299)
memory() {
    local broker restarts runner
    broker=$(timeout 20 kubectl -n "${NAMESPACE}" top pod "${KAFKA_POD}" --no-headers 2>/dev/null | awk '{print $3}')
    restarts=$(k get pod "${KAFKA_POD}" -o jsonpath='{.status.containerStatuses[0].restartCount}' 2>/dev/null)
    runner=$(free -m 2>/dev/null | awk '/^Mem:/ {print $3 "/" $2 "Mi"}')
    echo "broker ${broker:-?} (restarts ${restarts:-?}), runner ${runner:-?}"
}

sample() {  # sample <job>: one line of the sampler
    echo "backlog $(backlog "$1" 2>/dev/null || echo '?'); $(memory)"
}

marker_property() {  # marker_property <value>: the marker's hasE2ERange
    printf '{"id":"%s\\\\%s\\\\@none","entityId":"%s","name":"%s","nodeType":"@value","valueType":"http://www.w3.org/2001/XMLSchema#integer","type":"https://uri.etsi.org/ngsi-ld/Property","attributeValue":"%s","datasetId":"@none","deleted":false,"synced":true}\n' \
        "${MARKER}" "${RANGE_PROP}" "${MARKER}" "${RANGE_PROP}" "$1"
}

@test "the validation reads ${RATE} attribute records/s for ${DURATION}s and catches up within ${DRAIN_TIMEOUT}s" {
    local job waited=0 left peak sent_from sent_to alerts_from deadline
    job=$(job_id)
    [ -n "${job}" ]
    # The entities (the load gives them their values) and the marker with a valid value.
    python3 "${INJECT}" entities --prefix "${PREFIX}" --count "${COUNT}" --type "${RANGE_TYPE}" | publish "${ENTITY_TOPIC}"
    echo "{\"id\":\"${MARKER}\",\"type\":\"${RANGE_TYPE}\",\"deleted\":false}" | publish "${ENTITY_TOPIC}"
    marker_property 150 | publish "${ATTRIBUTES_TOPIC}"
    sleep 10
    sent_from=$(last_offset)
    progress "job ${job}; ${COUNT} entities; ${RATE}/s for ${DURATION}s from offset ${sent_from}; backlog before: $(backlog "${job}")"

    # The backlog and the memory every 15 s while the load runs, for the log; it
    # ends by itself, and teardown ends it if the test fails.
    progress "before the load: $(memory)"
    start_sampler $(( ${DURATION%.*} + PUBLISH_LIMIT )) 15 sample "${job}"
    python3 "${INJECT}" attributes --prefix "${PREFIX}" --count "${COUNT}" --attribute "${RANGE_PROP}" \
        --rate "${RATE}" --duration "${DURATION}" 2>"${BATS_FILE_TMPDIR}/inject.err" \
        | publish "${ATTRIBUTES_TOPIC}" $(( ${DURATION%.*} + PUBLISH_LIMIT ))
    stop_sampler
    sent_to=$(last_offset)
    progress "$(cat "${BATS_FILE_TMPDIR}/inject.err"); the topic now ends at ${sent_to}"
    # every record arrived
    [ $(( sent_to - sent_from )) -ge $(( ${RATE%.*} * ${DURATION%.*} )) ]

    # The violation after the load: its alert needs every record before it.
    alerts_from=$(alerts_end)
    marker_property 50 | publish "${ATTRIBUTES_TOPIC}"
    progress "the marker's violation is published; its alert is looked for from offset ${alerts_from} of ${BULK_ALERTS_TOPIC}"

    peak=0
    while true; do
        left=$(backlog "${job}") || left=-1
        [ "${left}" -le "${peak}" ] || peak=${left}
        [ "${left}" -ne 0 ] || break
        [ "${waited}" -lt "${DRAIN_TIMEOUT}" ] || {
            progress "still ${left} records behind ${DRAIN_TIMEOUT}s after the load"
            false
        }
        sleep 5
        waited=$(( waited + 5 ))
    done
    progress "caught up ${waited}s after the load (largest backlog seen after it: ${peak})"

    deadline=$(( SECONDS + ALERT_TIMEOUT ))
    until marker_alerted "${alerts_from}"; do
        [ "${SECONDS}" -lt "${deadline}" ] || {
            progress "no XONE alert for ${MARKER} at or after offset ${alerts_from} of ${BULK_ALERTS_TOPIC}" \
                "${ALERT_TIMEOUT}s after the backlog was read"
            false
        }
        sleep 3
    done
    progress "the marker's alert is in ${BULK_ALERTS_TOPIC} (from offset ${alerts_from})" \
        "$(( ALERT_TIMEOUT - deadline + SECONDS ))s after the backlog was read"
    # the same job throughout: no failover under the load
    [ "$(job_id)" = "${job}" ]
    [ "$(flink_get "/jobs/${job}" | jq -r '.state')" = RUNNING ]
}

@test "the injected entities are deleted again" {
    python3 "${INJECT}" deleted-entities --prefix "${PREFIX}" --count "${COUNT}" --type "${RANGE_TYPE}" | publish "${ENTITY_TOPIC}"
    echo "{\"id\":\"${MARKER}\",\"type\":\"${RANGE_TYPE}\",\"deleted\":true}" | publish "${ENTITY_TOPIC}"
}
