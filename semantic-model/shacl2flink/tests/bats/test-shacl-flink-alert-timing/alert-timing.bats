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
# When an alert reaches an operator, and what never does (openspec
# contracts/alert-forwarding, #1234), with the whole platform.
#
# Driven by `make test-flink-e2e`, which deploys tests/e2e-kms first.

DEBUG=${DEBUG:-false}          # true: kubefwd is already up
NAMESPACE=${NAMESPACE:-iff}
load "../lib/kafka"
load "../lib/kubefwd"
load "../lib/mqtt"

export EMQX_LABEL=apps.emqx.io/instance=emqx   # for lib/mqtt
ENTITY_TOPIC=iff.ngsild.entities
ATTRIBUTES_TOPIC=iff.ngsild.attributes
BULK_ALERTS_TOPIC=iff.alerts.bulk
ALERTS_TOPIC=iff.alerts
ALERTA_URL=${ALERTA_URL:-http://alerta.local/api}
E2E=https://industryfusion.github.io/contexts/example/v0/base_entities
RANGE_PROP=${E2E}/hasE2ERange
# From the device's message until Alerta has the alert, the median: ms.
ALERT_TIME_LIMIT=${ALERT_TIME_LIMIT:-2000}
CHANGES=${CHANGES:-20}
# One id for the file: bats sources it again for every test.
RUN_ID=${ALERT_TIMING_RUN_ID:-$(date +%s)}
MACHINE="urn:e2e-timing-machine:${RUN_ID}"
export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-600}

setup_file() {
    export ALERT_TIMING_RUN_ID="${RUN_ID}"
    kubefwd_kafka_start
}

teardown_file() {
    printf '{"id":"%s","type":"%s","deleted":true}\n' "${MACHINE}" "${E2E}/E2ERangeMachine" \
        | kafkacat -P -t "${ENTITY_TOPIC}" -b "${KAFKA_BOOTSTRAP}" || true
    kubefwd_kafka_stop
}

teardown() {
    [ -z "${MQTT_PID}" ] || kill "${MQTT_PID}" 2>/dev/null || true
    [ -z "${FORWARDED}" ] || mqtt_delete_service 2>/dev/null || true
}

alert_key() { printf '{"resource":"%s","event":"E2ETiming","environment":"Development"}' "$1"; }
raise() {
    printf '%s;{"resource":"%s","event":"E2ETiming","environment":"Development","service":["SHACL Validator"],"severity":"warning","customer":"customerA","text":"pair"}\n' \
        "$(alert_key "$1")" "$1"
}
clear_alert() { printf '%s;\n' "$(alert_key "$1")"; }   # -Z: an empty value is a null one

write() { kafkacat -P -Z -K';' -X linger.ms=0 -t "${BULK_ALERTS_TOPIC}" -b "${KAFKA_BOOTSTRAP}"; }

# pair_ms <first command> <second command> <resource>: writes two records about
# 300 ms apart and prints how far apart they are in the topic. More than the
# 200 ms that Core Services waited before #1234, less than the quiet time.
pair_ms() {
    local from
    from=$(kafka_end "${BULK_ALERTS_TOPIC}")
    # two senders that start 300 ms apart: one would send what it reads from a pipe at once
    "$1" "$3" | write 3>&- &
    sleep 0.3
    "$2" "$3" | write
    wait $!
    kafka_since "${BULK_ALERTS_TOPIC}" "${from}" -f '%T %k\n' | grep -F "\"$3\"" \
        | awk 'NR == 1 { first = $1 } { last = $1 } END { if (NR == 2) print last - first; else print 0 }'
}

# pair <first> <second> <resource>: tries again when the runner was too slow for the gap.
pair() {
    local gap
    for _ in 1 2 3 4 5; do
        gap=$(pair_ms "$@")
        echo "# the pair of $3 is ${gap} ms apart" >&3
        [ "${gap}" -le 210 ] || [ "${gap}" -ge 450 ] || return 0
        sleep 5
    done
    return 1
}

@test "a pair shorter than the quiet time reaches nobody: neither a standing alert closes nor a closed one opens" {
    local standing="urn:e2e-timing-standing:${RUN_ID}" closed="urn:e2e-timing-closed:${RUN_ID}" from one
    # the state before: one alert stands, the other was raised and is closed
    from=$(kafka_end "${ALERTS_TOPIC}")
    for one in "${standing}" "${closed}"; do
        raise "${one}" | write
        kafka_wait "${ALERTS_TOPIC}" "${from}" 1 ".resource == \"${one}\" and .severity == \"warning\"" > /dev/null
    done
    clear_alert "${closed}" | write
    kafka_wait "${ALERTS_TOPIC}" "${from}" 1 ".resource == \"${closed}\" and .severity == \"ok\"" > /dev/null

    from=$(kafka_end "${ALERTS_TOPIC}")
    pair clear_alert raise "${standing}"
    pair raise clear_alert "${closed}"
    # A fixed wait: that nothing arrives can't be polled for. Longer than an
    # alert took before #1234, when it waited for a heartbeat as well.
    sleep 6
    run kafka_since "${ALERTS_TOPIC}" "${from}"
    [ "${status}" -eq 0 ]
    forwarded=$(grep -E "${standing}|${closed}" <<<"${output}" || true)
    clear_alert "${standing}" | write
    [ -z "${forwarded}" ] || { echo "forwarded: ${forwarded}"; false; }
}

# The device's message: a value of the machine's range, through MQTT.
range_message() {
    printf '{"timestamp":%s,"metrics":[{"name":"Property/%s","timestamp":%s,"dataType":"string","value":"%s"}],"seq":1}\n' \
        "$2" "${RANGE_PROP}" "$2" "$1"
}

send_value() {
    local now
    now=$(date +%s%3N)
    range_message "$1" "${now}" >&"${MQTT_IN}"
    SENT_AT=${now}
}

@test "an alert is in Alerta within ${ALERT_TIME_LIMIT} ms of the device's message, in the median" {
    local config user password key from bulk_from alerts_from i
    config=$(kubectl -n "${NAMESPACE}" get cm/bridge-configmap -o jsonpath="{.data['config\.json']}")
    user=$(jq -r .mqtt.adminUsername <<<"${config}")
    password=$(jq -r .mqtt.adminPassword <<<"${config}")
    key=$(kubectl -n "${NAMESPACE}" get secret alerta -o jsonpath='{.data.alerta-admin-key}' | base64 -d)
    FORWARDED=true
    mqtt_setup_service
    # one connection, as a device has: QoS 1, a message per line
    coproc MQTT { exec mosquitto_pub -h 127.0.0.1 -p 1883 -u "${user}" -P "${password}" -q 1 -l \
        -t "spBv1.0/${NAMESPACE}/DDATA/e2e-timing-gateway/${MACHINE}" 3>&-; }
    MQTT_IN=${MQTT[1]}

    printf '{"id":"%s","type":"%s","deleted":false}\n' "${MACHINE}" "${E2E}/E2ERangeMachine" \
        | kafkacat -P -t "${ENTITY_TOPIC}" -b "${KAFKA_BOOTSTRAP}"
    # the way is open: one raise and one clear, not measured
    alerts_from=$(kafka_end "${ALERTS_TOPIC}")
    send_value 50
    kafka_wait "${ALERTS_TOPIC}" "${alerts_from}" 1 \
        ".resource == \"${MACHINE}\" and (.event | startswith(\"XoneConstraintComponent\")) and .severity == \"warning\"" > /dev/null
    alerts_from=$(kafka_end "${ALERTS_TOPIC}")
    send_value 5
    kafka_wait "${ALERTS_TOPIC}" "${alerts_from}" 1 \
        ".resource == \"${MACHINE}\" and (.event | startswith(\"XoneConstraintComponent\")) and .severity == \"ok\"" > /dev/null

    from=$(kafka_end "${ATTRIBUTES_TOPIC}")
    bulk_from=$(kafka_end "${BULK_ALERTS_TOPIC}")
    alerts_from=$(kafka_end "${ALERTS_TOPIC}")
    for i in $(seq 1 "${CHANGES}"); do
        # not in step with anything that happens once per second
        sleep "6.$((RANDOM % 10))"
        send_value $((i % 2 ? 50 : 5))
        echo "${SENT_AT} $((i % 2 ? 1 : 0))" >> "${BATS_TEST_TMPDIR}/sent"
    done
    sleep 8
    kafka_since "${ATTRIBUTES_TOPIC}" "${from}" -Z -f '%T\t%k\t%s\n' > "${BATS_TEST_TMPDIR}/attributes"
    kafka_since "${BULK_ALERTS_TOPIC}" "${bulk_from}" -Z -f '%T\t%k\t%s\n' > "${BATS_TEST_TMPDIR}/bulk"
    kafka_since "${ALERTS_TOPIC}" "${alerts_from}" -Z -f '%T\t%k\t%s\n' > "${BATS_TEST_TMPDIR}/alerts"
    curl -s -f -G -H "Authorization: Key ${key}" --data-urlencode "resource=${MACHINE}" \
        --data-urlencode "page-size=500" "${ALERTA_URL}/alerts/history" > "${BATS_TEST_TMPDIR}/alerta"
    run python3 "${BATS_TEST_DIRNAME}/alert_times.py" "${BATS_TEST_TMPDIR}" "${MACHINE}" XoneConstraintComponent \
        --limit "${ALERT_TIME_LIMIT}"
    echo "# ${output//$'\n'/$'\n'# }" >&3
    [ "${status}" -eq 0 ]
}
