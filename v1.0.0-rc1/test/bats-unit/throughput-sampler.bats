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
# The sampler of the throughput shard (#1299): a failed load test ends the shard in
# seconds. Before, the backlog loop kept running after the failed publish, and bats
# waited for it until the job timeout.

bats_require_minimum_version 1.5.0
ROOT="${BATS_TEST_DIRNAME}/../.."
SUITE="${ROOT}/semantic-model/shacl2flink/tests/bats/test-shacl-flink-throughput"

setup() {
    export SAMPLER_PIDFILE="${BATS_TEST_TMPDIR}/sampler.pid" SAMPLER_TAG=unit
    # shellcheck source=/dev/null
    . "${SUITE}/sampler.bash"
}

alive() { kill -0 "$1" 2>/dev/null; }

# suite <name> <body of its one test> [teardown]: a bats file with one failing test,
# run with a clean environment so that it does not take this file's BATS_ variables
suite() {
    # the test line is put together, so that bats does not take it for one of this file
    local at="@"
    cat > "${BATS_TEST_TMPDIR}/$1.bats" <<SUITE
load "${SUITE}/sampler.bash"
setup() { export SAMPLER_PIDFILE="\${BATS_FILE_TMPDIR}/sampler.pid"; }
${3:-}
${at}test "a load test whose publish fails" {
$2
}
SUITE
}

# the bodies and patterns are bats text, $ included
# shellcheck disable=SC2016
@test "the old loop, killed only after a successful publish, holds a failed test file until it is killed" {
    suite old '    ( while sleep 1; do echo "# backlog ?" >&3; done ) &
    sampler=$!
    false
    kill "${sampler}"'
    run timeout 10 env -i PATH="${PATH}" HOME="${HOME}" "${BATS_ROOT}/bin/bats" "${BATS_TEST_TMPDIR}/old.bats"
    [ "${status}" -eq 124 ]
}

@test "with start_sampler and stop_sampler in teardown, a failed test file ends at once" {
    suite new '    start_sampler 600 1 echo "backlog ?"
    false' 'teardown() { stop_sampler; }'
    SECONDS=0
    run timeout 30 env -i PATH="${PATH}" HOME="${HOME}" "${BATS_ROOT}/bin/bats" "${BATS_TEST_TMPDIR}/new.bats"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"not ok 1 a load test whose publish fails"* ]]
    [ "${SECONDS}" -lt 15 ]
}

@test "stop_sampler ends the sampler and what it runs" {
    start_sampler 600 0.2 sleep 30 3>/dev/null
    pid=$(cat "${SAMPLER_PIDFILE}")
    sleep 0.5
    alive "${pid}"
    stop_sampler
    sleep 0.3
    run ! alive "${pid}"
    [ ! -e "${SAMPLER_PIDFILE}" ]
    run stop_sampler
    [ "${status}" -eq 0 ]
}

@test "the sampler ends by itself after its time, though nobody stops it" {
    start_sampler 1 0.2 true 3>/dev/null
    pid=$(cat "${SAMPLER_PIDFILE}")
    sleep 2
    run ! alive "${pid}"
}

@test "each line carries the tag, the time and the command's output, or ? when the command fails" {
    start_sampler 1 0.3 echo "backlog 42" 3>"${BATS_TEST_TMPDIR}/lines"
    sleep 1.6
    grep -qE '^# \[unit\] [0-9]{2}:[0-9]{2}:[0-9]{2} backlog 42$' "${BATS_TEST_TMPDIR}/lines"
    start_sampler 1 0.3 false 3>"${BATS_TEST_TMPDIR}/failed"
    sleep 1.6
    grep -qE '^# \[unit\] [0-9:]{8} \?$' "${BATS_TEST_TMPDIR}/failed"
}

# shellcheck disable=SC2016
@test "load.bats stops the sampler in teardown, logs memory with the backlog, and limits every publish" {
    f="${SUITE}/load.bats"
    grep -q '^load "sampler"' "${f}"
    sed -n '/^teardown() {/,/^}/p' "${f}" | grep -q stop_sampler
    grep -q 'start_sampler .* sample "${job}"' "${f}"
    sed -n '/^sample() {/,/^}/p' "${f}" | grep -q 'memory'
    sed -n '/^publish() {/,/^}/p' "${f}" | grep -q 'timeout "${2:-${PUBLISH_LIMIT}}" kafkacat -P'
    run ! grep -qE '^\s*\(\s*$' "${f}"
}
