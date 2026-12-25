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
# kafka_tail (test/bats/lib/kafka.bash, #1200): a read of the last records of
# a topic falls back to its earliest record after retention. Against a real
# Kafka (3.9, a topic starting at 95 of 100): `-o -20 -e` read nothing,
# `-o -20 -e -X auto.offset.reset=earliest` read the five records it holds.
# Here kafkacat is a stub; these tests keep the call as it was proven and keep
# every tail read of the suites going through it.

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."

setup() {
    WORK="$(mktemp -d)"
    mkdir -p "${WORK}/bin"
    cat > "${WORK}/bin/kafkacat" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "${WORK}/args"
echo record
EOF
    chmod +x "${WORK}/bin/kafkacat"
    export WORK
    PATH="${WORK}/bin:${PATH}"
    # shellcheck source=/dev/null  # checked on its own
    . "${REPO}/test/bats/lib/kafka.bash"
}

teardown() {
    rm -rf "${WORK}"
}

@test "kafka_tail reads the last records to the end, falling back to the earliest record" {
    run kafka_tail iff.ngsild.entities 2000 -f '%s\n'
    [ "${status}" -eq 0 ]
    [ "${output}" = "record" ]
    [ "$(tr '\n' ' ' < "${WORK}/args")" = "-C -t iff.ngsild.entities -b my-cluster-kafka-bootstrap:9092 -o -2000 -e -X auto.offset.reset=earliest -f %s\n " ]
}

@test "kafka_tail ends a read that hangs within its time limit" {
    printf '#!/usr/bin/env bash\nsleep 30\n' > "${WORK}/bin/kafkacat"
    start=${SECONDS}
    KAFKA_TAIL_TIMEOUT=1 run kafka_tail t 5
    [ "${status}" -eq 124 ]
    [ $(( SECONDS - start )) -lt 10 ]
}

@test "no suite reads the last records of a topic without kafka_tail" {
    # An offset before the end (-o -<n>) outside the helper reads nothing once
    # retention moved the topic's start past it.
    found=$(find "${REPO}/test/bats" "${REPO}/semantic-model" -path '*/node_modules' -prune -o \
        \( -name '*.bats' -o -name '*.bash' -o -name '*.sh' \) -type f -print0 \
        | xargs -0 grep -nE -- '(^|[[:space:]])-o +-[0-9]+' || true)
    [ -z "${found}" ] || { echo "tail reads without kafka_tail: ${found}"; false; }
}

# kafka_end, kafka_since and kafka_wait (#1223, #1231). The stub is a topic:
# one record per line of ${WORK}/topic, the offset is the line number from 0.
topic_stub() {
    : > "${WORK}/topic"
    cat > "${WORK}/bin/kafkacat" <<'EOF'
#!/usr/bin/env bash
if [ "$1" = "-Q" ]; then echo "t [0] offset $(wc -l < "${WORK}/topic")"; exit 0; fi
while [ $# -gt 0 ]; do [ "$1" = "-o" ] && offset=$2; shift; done
tail -n "+$((offset + 1))" "${WORK}/topic"
EOF
    chmod +x "${WORK}/bin/kafkacat"
    export KAFKA_WAIT_INTERVAL=0.2
}

@test "kafka_wait waits for a record that comes late, and reads only what came after the offset" {
    topic_stub
    echo '{"entityId":"x","n":1}' >> "${WORK}/topic"
    from=$(kafka_end t)
    [ "${from}" = 1 ]
    (sleep 3; echo '{"entityId":"x","n":2}' >> "${WORK}/topic") &
    run --separate-stderr kafka_wait t "${from}" 1 '.entityId == "x"'
    [ "${status}" -eq 0 ]
    [ "${output}" = '{"entityId":"x","n":2}' ]
}

@test "kafka_wait counts the records that meet the condition and prints all of them" {
    topic_stub
    printf '%s\n' '{"entityId":"x","n":1}' '----New Test----' '{"entityId":"y","n":2}' '' '7' '{"entityId":"x","n":3}' \
        '{"entityId":"x","n":4}' > "${WORK}/topic"
    run --separate-stderr kafka_wait t 0 2 '.entityId == "x"'
    [ "${status}" -eq 0 ]
    [ "$(jq -s -c 'map(.n)' <<<"${output}")" = '[1,3,4]' ]
}

@test "kafka_wait says what the topic holds when its time is up" {
    topic_stub
    echo '{"entityId":"y","n":2}' > "${WORK}/topic"
    KAFKA_WAIT_TIMEOUT=1 run --separate-stderr kafka_wait t 0 1 '.entityId == "x"'
    [ "${status}" -eq 1 ]
    [ -z "${output}" ]
    # shellcheck disable=SC2154  # bats sets stderr
    [[ "${stderr}" == *'0 of 1 records with .entityId == "x" within 1 s'*'{"entityId":"y","n":2}'* ]]
    KAFKA_WAIT_TIMEOUT=1 run --separate-stderr kafka_wait t 1 1
    [ "${status}" -eq 1 ]
    [[ "${stderr}" == *'Since offset 1 it holds:'*'nothing'* ]]
}

@test "kafka_end fails without an offset" {
    printf '#!/usr/bin/env bash\nexit 1\n' > "${WORK}/bin/kafkacat"
    run kafka_end t
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"no end offset of topic t"* ]]
}

@test "the bridge and device suites wait for their records and leave no consumer behind" {
    local suite
    for suite in test-bridges/test-debezium-bridge.bats test-device-connection/test-device-authorization.bats; do
        grep -q 'kafka_wait ' "${REPO}/test/bats/${suite}"
        if grep -nE 'kafkacat -C|-o end|killall kafkacat$' "${REPO}/test/bats/${suite}"; then echo "${suite}"; false; fi
    done
    # what is stopped with the port-forward right after has to be with the broker
    [ "$(grep -c 'mqtt_publish ' "${REPO}/test/bats/test-device-connection/test-device-authorization.bats")" -eq 4 ]
}
