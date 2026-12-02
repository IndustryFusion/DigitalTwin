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
# The validation runs as the high-throughput profile deploys it
# (helm/README.md): the HashMap state backend with no RocksDB option, its own
# parallelism, one slot per TaskManager, and full checkpoints every 60 s that
# complete. Driven by `make test-flink-throughput-e2e` on a platform and a
# validation deployed with HELMFILE_ENVIRONMENT=highthroughput(-ci), before
# test-shacl-flink-scorpio-e2e and load.bats run against the same deployment.

NAMESPACE=${NAMESPACE:-iff}
STATEMENTSET=shacl-validation
EXPECTED_PARALLELISM=${EXPECTED_PARALLELISM:-2}
EXPECTED_CHECKPOINT_MS=${EXPECTED_CHECKPOINT_MS:-60000}
# The first checkpoint comes one interval after the start; a full one of the
# e2e KMS's state takes seconds.
CHECKPOINT_TIMEOUT=${CHECKPOINT_TIMEOUT:-240}
KUBECTL_LIMIT=${KUBECTL_LIMIT:-60}

k() {
    timeout "${KUBECTL_LIMIT}" kubectl -n "${NAMESPACE}" "$@"
}

progress() {  # a line in the CI log as it happens, findable by its tag
    echo "# [throughput-profile] $(date -u +%H:%M:%S) $*" >&3
}

# flink_get <path>: the Flink REST API, through the JobManager's pod
flink_get() {
    local jm
    jm=$(k get pods -l component=jobmanager -o jsonpath='{.items[0].metadata.name}') || return 1
    k exec "${jm}" -c flink-main-container -- curl -s -g -m 10 "http://localhost:8081$1"
}

settings() {  # the statementset's sqlsettings as one JSON object
    k get beamsqlstatementset "${STATEMENTSET}" -o json | jq -c '.spec.sqlsettings | add'
}

job_id() {
    k get beamsqlstatementset "${STATEMENTSET}" -o jsonpath='{.status.job_id}'
}

@test "the statementset runs on HashMap, with no RocksDB option and its own parallelism" {
    local s
    s=$(settings)
    progress "sqlsettings: ${s}"
    [ "$(jq -r '."state.backend"' <<<"${s}")" = hashmap ]
    [ "$(jq -r '."parallelism.default"' <<<"${s}")" = "${EXPECTED_PARALLELISM}" ]
    [ "$(jq -r '."execution.checkpointing.interval"' <<<"${s}")" != null ]
    run jq -r 'keys[] | select(test("rocksdb|state\\.backend\\.incremental"))' <<<"${s}"
    [ -z "${output}" ]
}

@test "the job checkpoints every 60 s with the HashMap backend" {
    local job config
    job=$(job_id)
    [ -n "${job}" ]
    config=$(flink_get "/jobs/${job}/checkpoints/config")
    progress "checkpoint config of ${job}: ${config}"
    [ "$(jq -r '.mode' <<<"${config}")" = exactly_once ] || [ "$(jq -r '.mode' <<<"${config}")" = at_least_once ]
    [ "$(jq -r '.interval' <<<"${config}")" = "${EXPECTED_CHECKPOINT_MS}" ]
    # The state backend as Flink reports it, when this version does.
    backend=$(jq -r '.state_backend // empty' <<<"${config}")
    [ -z "${backend}" ] || [[ "${backend}" == *HashMap* ]]
}

@test "the job runs at the validation's parallelism on TaskManagers of one slot" {
    local job parallelism slots
    job=$(job_id)
    parallelism=$(flink_get "/jobs/${job}" | jq '[.vertices[].parallelism] | max')
    progress "highest vertex parallelism: ${parallelism}"
    [ "${parallelism}" -eq "${EXPECTED_PARALLELISM}" ]
    slots=$(flink_get /taskmanagers | jq -c '[.taskmanagers[].slotsNumber] | unique')
    progress "slots per TaskManager: ${slots}, TaskManagers: $(flink_get /taskmanagers | jq '.taskmanagers | length')"
    [ "${slots}" = "[1]" ]
}

@test "a full checkpoint of the job completes" {
    local job waited=0 completed
    job=$(job_id)
    while true; do
        completed=$(flink_get "/jobs/${job}/checkpoints" | jq -r '.counts.completed // 0')
        [ "${completed}" -ge 1 ] && break
        [ "${waited}" -lt "${CHECKPOINT_TIMEOUT}" ] || {
            progress "no completed checkpoint after ${waited}s: $(flink_get "/jobs/${job}/checkpoints" | jq -c '.counts, .latest.failed')"
            false
        }
        sleep 10
        waited=$(( waited + 10 ))
    done
    progress "checkpoints: $(flink_get "/jobs/${job}/checkpoints" | jq -c '{counts, size: .latest.completed.state_size, duration: .latest.completed.end_to_end_duration}')"
}
