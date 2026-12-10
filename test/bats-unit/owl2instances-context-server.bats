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
# The owl2instances tests serve their JSON-LD context from a local server.
# Every run must use its own free port and stop only its own server, so two
# runs at the same time don't break each other (gh-1327).

bats_require_minimum_version 1.5.0

OWL2INSTANCES_TESTS="${BATS_TEST_DIRNAME}/../../semantic-model/opcua/tests/owl2instances"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    printf '{"@context": {"run": "%s"}}\n' "${BATS_TEST_NAME}" > context.jsonld.test
    # shellcheck disable=SC1091 # checked on its own in the Build workflow
    source "${OWL2INSTANCES_TESTS}/context_server.bash"
}

teardown() {
    stop_context_server
    if [ -n "${OTHER_PID:-}" ]; then
        kill "${OTHER_PID}" 2>/dev/null || true
        wait "${OTHER_PID}" 2>/dev/null || true
    fi
}

# A server of "another run": the same serve_context.py, started apart from this run.
start_other_server() {
    python3 "${OWL2INSTANCES_TESTS}/serve_context.py" -p "$1" context.jsonld.test > /dev/null 2>&1 &
    OTHER_PID=$!
    for _ in $(seq 50); do
        curl -sf "http://localhost:$1/context.jsonld" > /dev/null && return 0
        sleep 0.1
    done
    return 1
}

free_port() {
    python3 -c 'import socket; s = socket.socket(); s.bind(("", 0)); print(s.getsockname()[1])'
}

@test "the context server serves the context on the port it reports" {
    start_context_server context.jsonld.test
    [ -n "${CONTEXT_SERVER_PORT}" ]
    [ "${LOCAL_CONTEXT}" = "http://localhost:${CONTEXT_SERVER_PORT}/context.jsonld" ]
    run curl -sf "${LOCAL_CONTEXT}"
    [ "$status" -eq 0 ]
    [[ "$output" == *"${BATS_TEST_NAME}"* ]]
}

@test "a run starts its server although another run's server holds the port" {
    port=$(free_port)
    start_other_server "${port}"
    start_context_server context.jsonld.test
    [ "${CONTEXT_SERVER_PORT}" != "${port}" ]
    curl -sf "${LOCAL_CONTEXT}" > /dev/null
}

@test "stopping a run's server leaves another run's server running" {
    port=$(free_port)
    start_other_server "${port}"
    start_context_server context.jsonld.test
    own=${CONTEXT_SERVER_PID}
    stop_context_server
    run kill -0 "${own}"
    [ "$status" -ne 0 ]
    kill -0 "${OTHER_PID}"
    curl -sf "http://localhost:${port}/context.jsonld" > /dev/null
}

@test "two runs at the same time get different ports and both serve" {
    start_context_server context.jsonld.test
    first_pid=${CONTEXT_SERVER_PID} first_context=${LOCAL_CONTEXT}
    CONTEXT_SERVER_PID=
    start_context_server context.jsonld.test
    [ "${LOCAL_CONTEXT}" != "${first_context}" ]
    curl -sf "${first_context}" > /dev/null
    curl -sf "${LOCAL_CONTEXT}" > /dev/null
    kill "${first_pid}"
    wait "${first_pid}" 2>/dev/null || true
}

@test "a context server that cannot start makes the start fail" {
    run start_context_server no-such-file.jsonld
    [ "$status" -ne 0 ]
    [[ "$output" == *"ended before it listened"* ]]
}

@test "the expected instances are compared with this run's context" {
    start_context_server context.jsonld.test
    printf '{"@context": ["%s"]}\n' "${EXPECTED_CONTEXT}" > expected.instances
    expected_with_local_context expected.instances copy.jsonld
    grep -qF "\"${LOCAL_CONTEXT}\"" copy.jsonld
    [ "$(grep -c 8099 copy.jsonld)" -eq 0 ] || [ "${CONTEXT_SERVER_PORT}" = 8099 ]
}

@test "test.bash neither uses a fixed port nor stops servers by name" {
    [ "$(grep -c 'pkill' "${OWL2INSTANCES_TESTS}/test.bash")" -eq 0 ]
    [ "$(grep -c -- '-p 8099\|_PORT=8099' "${OWL2INSTANCES_TESTS}/test.bash")" -eq 0 ]
    grep -q 'source ./context_server.bash' "${OWL2INSTANCES_TESTS}/test.bash"
}
