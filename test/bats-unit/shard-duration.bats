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
# A K8s e2e shard reports its duration and its phases in the job summary,
# and a shard above the warning threshold is flagged without failing (#1207).

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${REPO}/.github/scripts/shard-duration.sh"
WORKFLOW="${REPO}/.github/workflows/k8s-e2e.yaml"

setup() {
    export SHARD_MARKS="${BATS_TEST_TMPDIR}/marks"
    export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary"
    unset SHARD_LIMIT_MINUTES SHARD_WARN_MINUTES
}

mark() {  # mark <minutes after the start> <phase>
    SHARD_NOW=$(( 1000000 + $1 * 60 )) "${SCRIPT}" mark "${@:2}"
}

report_at() {  # report_at <minutes after the start> <shard>
    SHARD_NOW=$(( 1000000 + $1 * 60 )) run "${SCRIPT}" report "$2"
}

@test "the summary names the shard, its minutes, the limit and each phase" {
    mark 0 start
    mark 2 images loaded
    mark 14 platform installed
    mark 20 flink jobs running
    report_at 78 flink-deploy
    [ "${status}" -eq 0 ]
    grep -qx '### e2e (flink-deploy): 78.0 of 120 minutes' "${GITHUB_STEP_SUMMARY}"
    grep -qx '| images loaded | 2.0 |' "${GITHUB_STEP_SUMMARY}"
    grep -qx '| platform installed | 12.0 |' "${GITHUB_STEP_SUMMARY}"
    grep -qx '| flink jobs running | 6.0 |' "${GITHUB_STEP_SUMMARY}"
    grep -qx '| rest, until this report | 58.0 |' "${GITHUB_STEP_SUMMARY}"
}

@test "the summary names the runner's CPUs, which tell a slow runner apart" {
    mark 0 start
    report_at 5 device
    grep -qE "^Runner: $(nproc) CPUs, " "${GITHUB_STEP_SUMMARY}"
}

@test "a shard below the threshold is not flagged" {
    mark 0 start
    report_at 99 flink-deploy
    [ "${status}" -eq 0 ]
    [[ "${output}" != *"::warning"* ]]
}

@test "a shard at or above 100 minutes is flagged as a warning, and the step still succeeds" {
    mark 0 start
    report_at 113 flink-deploy
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"::warning title=e2e (flink-deploy) is slow::113.0 of 120 minutes, above the warning threshold of 100"* ]]
    mark 0 start
    report_at 100 broker
    [[ "${output}" == *"::warning title=e2e (broker) is slow::"* ]]
}

@test "the limit and the threshold come from the environment" {
    mark 0 start
    SHARD_LIMIT_MINUTES=90 SHARD_WARN_MINUTES=60 report_at 61 device
    [ "${status}" -eq 0 ]
    grep -qx '### e2e (device): 61.0 of 90 minutes' "${GITHUB_STEP_SUMMARY}"
    [[ "${output}" == *"above the warning threshold of 60"* ]]
}

@test "without a start mark the report warns that the duration is unknown, and succeeds" {
    report_at 10 device
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"no start mark"* ]]
}

@test "a call without its argument is refused" {
    run "${SCRIPT}" mark
    [ "${status}" -eq 2 ]
    run "${SCRIPT}" report
    [ "${status}" -eq 2 ]
    run "${SCRIPT}" other
    [ "${status}" -eq 2 ]
}

@test "the e2e job marks its start and its phases, and reports even when a step failed" {
    grep -q 'shard-duration.sh"\? mark start' "${WORKFLOW}"
    grep -q 'shard-duration.sh"\? mark images loaded' "${WORKFLOW}"
    grep -q 'shard-duration.sh"\? mark platform installed' "${WORKFLOW}"
    grep -q 'shard-duration.sh"\? mark flink jobs running' "${WORKFLOW}"
    report=$(yq -r '.jobs.e2e.steps[] | select(.name == "Shard duration")' "${WORKFLOW}")
    [ "$(yq -r '.if' <<<"${report}")" = 'always()' ]
    # shellcheck disable=SC2016  # a literal GitHub expression
    [[ "$(yq -r '.run' <<<"${report}")" == *'shard-duration.sh" report "${{ matrix.shard }}"'* ]]
    # the limit the report states is the job's own
    [ "$(yq -r '.env.SHARD_LIMIT_MINUTES' <<<"${report}")" = "$(yq -r '.jobs.e2e."timeout-minutes"' "${WORKFLOW}")" ]
}
