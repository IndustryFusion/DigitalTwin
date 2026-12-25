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
# The K8s workflows wait for kubefwd's forwards to answer before the suites
# run, instead of a fixed sleep after which the first suite could still see
# the forwarded Kafka refuse the connection (#1072). A local listener stands
# in for a forwarded service.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${ROOT}/test/wait-for-kubefwd.sh"
# probe every second, so that the tests stay short
export KUBEFWD_WAIT_INTERVAL=1

free_port() {
    python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

# Listens on 127.0.0.1:$1 after $2 seconds; teardown stops it.
listen() {
    (sleep "$2"; exec python3 -m http.server --bind 127.0.0.1 "$1") >/dev/null 2>&1 &
    echo $! >> "${BATS_TEST_TMPDIR}/listeners"
}

teardown() {
    if [ -f "${BATS_TEST_TMPDIR}/listeners" ]; then
        while read -r pid; do
            pkill -P "${pid}" 2>/dev/null || true
            kill "${pid}" 2>/dev/null || true
        done < "${BATS_TEST_TMPDIR}/listeners"
    fi
}

@test "returns at once when every endpoint answers" {
    a=$(free_port); b=$(free_port)
    listen "${a}" 0; listen "${b}" 0
    # the listeners need a moment to bind; the script's own retry covers it
    run bash "${SCRIPT}" 20 "127.0.0.1:${a}" "localhost:${b}"
    echo "${output}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"forwarded and answering: 127.0.0.1:${a} localhost:${b}"* ]]
}

@test "waits for an endpoint that answers only later" {
    a=$(free_port)
    listen "${a}" 4
    start=$(date +%s)
    run bash "${SCRIPT}" 30 "127.0.0.1:${a}"
    echo "${output}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *"not answering yet: 127.0.0.1:${a}"* ]]
    [ $(( $(date +%s) - start )) -ge 4 ]
}

@test "fails within the limit naming only the endpoint that never answers" {
    up=$(free_port); down=$(free_port)
    listen "${up}" 0
    start=$(date +%s)
    run --separate-stderr bash "${SCRIPT}" 3 "127.0.0.1:${up}" "127.0.0.1:${down}"
    echo "${output}"
    # shellcheck disable=SC2154  # stderr is assigned by run --separate-stderr
    echo "${stderr}"
    [ "$status" -eq 1 ]
    [ "${stderr}" = "kubefwd did not forward 127.0.0.1:${down} within 3s" ]
    [ $(( $(date +%s) - start )) -lt 15 ]
}

@test "a name that does not resolve counts as not ready" {
    run --separate-stderr bash "${SCRIPT}" 1 no-such-service.invalid:9092
    [ "$status" -eq 1 ]
    # shellcheck disable=SC2154  # stderr is assigned by run --separate-stderr
    [[ "${stderr}" == *"no-such-service.invalid:9092"* ]]
}

@test "without endpoints it waits for the forwarded Kafka and MQTT" {
    # A stub timeout refuses every probe, so a kubefwd running on this
    # machine cannot answer for the real names.
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/bash\nexit 1\n' > "${BATS_TEST_TMPDIR}/bin/timeout"
    chmod +x "${BATS_TEST_TMPDIR}/bin/timeout"
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" run --separate-stderr bash "${SCRIPT}" 0
    [ "$status" -eq 1 ]
    # shellcheck disable=SC2154  # stderr is assigned by run --separate-stderr
    [ "${stderr}" = "kubefwd did not forward my-cluster-kafka-bootstrap:9092 my-cluster-nodes-0.my-cluster-kafka-brokers.iff.svc:9092 emqx-listeners:1883 within 0s" ]
}

# The steps that run suites (the nightly has a second one for the outage
# suites, #1539): each starts kubefwd, then waits for it. Printed apart by NUL.
suite_steps() {
    python3 - "$1" <<'EOF'
import sys, yaml
jobs = yaml.safe_load(open(sys.argv[1]))['jobs']
runs = [s['run'] for j in jobs.values() for s in j.get('steps', [])
        if 'kubefwd' in s.get('run', '') and 'bats' in s.get('run', '')]
assert runs, 'no step runs suites with kubefwd'
sys.stdout.write('\0'.join(runs))
EOF
}

@test "both K8s workflows wait for kubefwd instead of sleeping a fixed time" {
    for wf in k8s-e2e.yaml k8s-tests.yaml; do
        run suite_steps "${ROOT}/.github/workflows/${wf}"
        echo "${wf}: ${output}"
        [ "$status" -eq 0 ]
        run python3 - "${output}" <<'EOF'
import re, sys
for step in sys.argv[1].split('\0'):
  lines = [l.strip() for l in step.splitlines()]
  fwd = next(i for i, l in enumerate(lines) if 'kubefwd' in l and l.endswith('&'))
  wait = next(i for i, l in enumerate(lines) if 'wait-for-kubefwd.sh' in l)
  suites = next(i for i, l in enumerate(lines) if re.search(r'\bbats\b', l))
  assert fwd < wait < suites, (fwd, wait, suites)
  # no fixed sleep between starting kubefwd and the suites
  assert not any(l.startswith('sleep') for l in lines[fwd:suites]), lines[fwd:suites]
EOF
        echo "${output}"
        [ "$status" -eq 0 ]
    done
}

@test "the script is linted with the other workflow scripts" {
    grep -q 'wait-for-kubefwd.sh' "${ROOT}/.github/workflows/build.yaml"
}

# kubefwd_kafka_start and _stop (test/bats/lib/kubefwd.bash, #1510). The stub
# kubefwd forwards the second name only from the start on that ${GOOD_FROM}
# says, as one does that loses it to the kubefwd before it.
kubefwd_stub() {
    local bin="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin}"
    cat > "${bin}/kubefwd" <<'EOF'
#!/bin/bash
echo "start $*" >> "${BATS_TEST_TMPDIR}/calls"
echo "${PORT_A}" > "${BATS_TEST_TMPDIR}/up"
[ "$(grep -c '^start' "${BATS_TEST_TMPDIR}/calls")" -lt "${GOOD_FROM}" ] || echo "${PORT_B}" >> "${BATS_TEST_TMPDIR}/up"
EOF
    # the probe of wait-for-kubefwd.sh: timeout 2 bash -c ... host port
    cat > "${bin}/timeout" <<'EOF'
#!/bin/bash
grep -qx "${*: -1}" "${BATS_TEST_TMPDIR}/up" 2>/dev/null
EOF
    # shellcheck disable=SC2016  # expanded by the stubs
    printf '#!/bin/bash\necho stop >> "${BATS_TEST_TMPDIR}/calls"; rm -f "${BATS_TEST_TMPDIR}/up"\n' > "${bin}/killall"
    # the kubefwd that was stopped is there for two more looks
    # shellcheck disable=SC2016
    printf '#!/bin/bash\necho look >> "${BATS_TEST_TMPDIR}/calls"; [ "$(grep -c look "${BATS_TEST_TMPDIR}/calls")" -le 2 ]\n' > "${bin}/pgrep"
    chmod +x "${bin}"/*
    PATH="${bin}:${PATH}"
    export BATS_TEST_TMPDIR PORT_A=9092 PORT_B=9093 GOOD_FROM=$1 SUDO='' DEBUG=false
    export KUBEFWD_KAFKA_ENDPOINTS="bootstrap:9092 broker:9093" KUBEFWD_ATTEMPT_TIMEOUT=2
    # shellcheck source=/dev/null  # checked on its own
    . "${ROOT}/test/bats/lib/kubefwd.bash"
}

@test "kubefwd is started again when only the bootstrap name answers" {
    kubefwd_stub 2
    run kubefwd_kafka_start
    echo "${output}"
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"kubefwd did not forward broker:9093 within 2s"* ]]
    [[ "${output}" == *"attempt 1 of 3"*"forwarded and answering: bootstrap:9092 broker:9093"* ]]
    # the second start comes after the first one has ended
    [ "$(tr '\n' ' ' < "${BATS_TEST_TMPDIR}/calls")" = \
        "start -n iff -l app.kubernetes.io/name=kafka svc stop look look look start -n iff -l app.kubernetes.io/name=kafka svc " ]
}

@test "the start fails after its attempts and names what is missing" {
    kubefwd_stub 9
    KUBEFWD_ATTEMPTS=2 run kubefwd_kafka_start
    echo "${output}"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"broker:9093"*"attempt 2 of 2"* ]]
    [ "$(grep -c '^start' "${BATS_TEST_TMPDIR}/calls")" -eq 2 ]
}

@test "with DEBUG=true kubefwd is neither started nor stopped" {
    kubefwd_stub 1
    export DEBUG=true
    printf '9092\n9093\n' > "${BATS_TEST_TMPDIR}/up"
    kubefwd_kafka_start
    kubefwd_kafka_stop
    [ ! -e "${BATS_TEST_TMPDIR}/calls" ]
}

@test "every suite that forwards Kafka itself does it through the helper" {
    found=$(grep -rnE 'kubefwd -n|killall kubefwd|wait-for-kubefwd' "${ROOT}/test/bats" \
        "${ROOT}/semantic-model/shacl2flink/tests/bats" --include='*.bats' --include='*.bash' | grep -v '/lib/kubefwd.bash:' || true)
    [ -z "${found}" ] || { echo "${found}"; false; }
    [ "$(grep -rl 'kubefwd_kafka_start' "${ROOT}/test/bats" "${ROOT}/semantic-model/shacl2flink/tests/bats" --include='*.bats' | wc -l)" -ge 9 ]
}
