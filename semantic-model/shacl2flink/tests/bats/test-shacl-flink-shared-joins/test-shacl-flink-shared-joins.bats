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
# The shared join chain of the deployed validation (lib/shared_joins.py).
# Driven by `make test-flink-e2e` right after its deploy of tests/e2e-kms: the
# other suites pass with both forms, so only the running job's plan shows that
# the property and the relationship checks read their join chain once.

SHACL2FLINK="${BATS_TEST_DIRNAME}/../../.."
NAMESPACE=${NAMESPACE:-iff}
STATEMENTSET=shacl-validation
KUBECTL_LIMIT=${KUBECTL_LIMIT:-60}

k() {
    timeout "${KUBECTL_LIMIT}" kubectl -n "${NAMESPACE}" "$@"
}

progress() {  # a line in the CI log as it happens, findable by its tag
    echo "# [shared-joins-e2e] $(date -u +%H:%M:%S) $*" >&3
}

# flink_get <path>: the Flink REST API, through the JobManager's pod
flink_get() {
    local jm
    jm=$(k get pods -l component=jobmanager -o jsonpath='{.items[0].metadata.name}') || return 1
    k exec "${jm}" -c flink-main-container -- curl -s -g -m 10 "http://localhost:8081$1"
}

@test "the running job reads each check's join chain once, as the build says" {
    local job expected found plan="${BATS_FILE_TMPDIR}/plan.json"
    job=$(k get beamsqlstatementset "${STATEMENTSET}" -o jsonpath='{.status.job_id}')
    flink_get "/jobs/${job}/plan" > "${plan}"
    expected=$(cat "${SHACL2FLINK}/output/shared-join-statements.txt")
    found=$(python3 "${SHACL2FLINK}/shared_join_statements.py" "${plan}")
    progress "job ${job}: ${found} statements read their join chain once, ${expected} built"
    [ -n "${expected}" ] && [ "${found}" = "${expected}" ]
    # the defaults share the chain; SHARED_JOINS=0 builds none
    if [ "${SHARED_JOINS:-1}" = 0 ]; then [ "${found}" -eq 0 ]; else [ "${found}" -gt 0 ]; fi
}
