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
# A hook Job that the Keycloak upgrade test waits for in vain says why (#1621):
# its conditions, its pods' container states, its own log and the newest
# events. run_hook_job is taken from the test file as it is, and runs against
# stubs for kubectl, helm and yq; no cluster is touched.

# shellcheck disable=SC2016,SC2028,SC2034  # literal stub text; constants read by the sourced run_hook_job
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
UPGRADE_TEST="${ROOT}/test/bats/test-keycloak/test-keycloak-xana-identity-upgrade.bats"

setup() {
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${BIN}"
    : > "${LOG}"
    # kubectl: the Job's wait fails with WAIT_FAILS; every call is logged
    {
        echo '#!/bin/sh'
        echo "printf 'kubectl %s\\n' \"\$*\" >> '${LOG}'"
        echo 'case "$*" in'
        echo '    *" wait "*) [ -n "${WAIT_FAILS}" ] && { echo "error: timed out waiting for the condition on jobs/keycloak-xana-identity-test" >&2; exit 1; }; echo "condition met" ;;'
        echo '    *"get job keycloak-xana-identity-test -o jsonpath"*) echo "Failed=True BackoffLimitExceeded: Job has reached the specified backoff limit" ;;'
        echo '    *"get pods -l job-name=keycloak-xana-identity-test -o jsonpath"*) echo "keycloak-xana-identity-test-x Failed"; echo "  kcadm: {\"terminated\":{\"exitCode\":1,\"reason\":\"Error\"}}" ;;'
        echo '    *"logs -l job-name=keycloak-xana-identity-test"*) echo "[pod/keycloak-xana-identity-test-x/kcadm] the realm iff answered 409" ;;'
        echo '    *"logs job/keycloak-xana-identity-test"*) echo "kcadm: done" ;;'
        echo '    *"get events"*) echo "Warning  BackoffLimitExceeded  job/keycloak-xana-identity-test" ;;'
        echo 'esac'
    } > "${BIN}/kubectl"
    printf '#!/bin/sh\necho "kind: Job"\n' > "${BIN}/helm"
    printf '#!/bin/sh\ncat\n' > "${BIN}/yq"
    chmod +x "${BIN}/kubectl" "${BIN}/helm" "${BIN}/yq"
    export PATH="${BIN}:${PATH}"
    # run_hook_job exactly as the upgrade test has it, with the diagnostics it sources
    awk '/^run_hook_job\(\) \{/,/^\}/' "${UPGRADE_TEST}" > "${BATS_TEST_TMPDIR}/run_hook_job.bash"
    grep -q 'job_failure_diagnostics' "${BATS_TEST_TMPDIR}/run_hook_job.bash"
}

hook() {  # hook <log file>: run_hook_job of the upgrade test, with its constants
    # shellcheck source=/dev/null
    . "${ROOT}/test/install-diagnostics.bash"
    # shellcheck source=/dev/null
    . "${BATS_TEST_TMPDIR}/run_hook_job.bash"
    NAMESPACE=iff RELEASE=keycloak JOB=keycloak-xana-identity TEST_JOB=keycloak-xana-identity-test
    run_hook_job "$1"
}

@test "a hook Job that does not complete prints its conditions, pods, log and the events, and fails" {
    WAIT_FAILS=1 run hook "${BATS_TEST_TMPDIR}/job.log"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"=== the Job keycloak-xana-identity-test did not complete"* ]]
    [[ "${output}" == *"Failed=True BackoffLimitExceeded: Job has reached the specified backoff limit"* ]]
    [[ "${output}" == *"keycloak-xana-identity-test-x Failed"* ]]
    [[ "${output}" == *'"reason":"Error"'* ]]
    [[ "${output}" == *"the realm iff answered 409"* ]]
    [[ "${output}" == *"Warning  BackoffLimitExceeded"* ]]
    # kubectl's own error line is kept as well
    [[ "${output}" == *"error: timed out waiting for the condition"* ]]
}

@test "the diagnostics only read, in namespace iff, and print nothing that can carry a secret value" {
    WAIT_FAILS=1 run hook "${BATS_TEST_TMPDIR}/job.log"
    [ "${status}" -eq 1 ]
    run ! grep -E 'kubectl .*(describe| -o yaml| -o json( |$)|secret)' "${LOG}"
    # after the wait: reads only
    run ! grep -vE '^kubectl -n iff (delete job keycloak-xana-identity-test --ignore-not-found --wait|apply -f -|wait |get |logs )' "${LOG}"
    run -0 grep -c 'logs -l job-name=keycloak-xana-identity-test' "${LOG}"
}

@test "a hook Job that completes prints no diagnostics and keeps its log" {
    run hook "${BATS_TEST_TMPDIR}/job.log"
    [ "${status}" -eq 0 ]
    [[ "${output}" != *"did not complete"* ]]
    [ "$(cat "${BATS_TEST_TMPDIR}/job.log")" = "kcadm: done" ]
    run ! grep -q 'get events' "${LOG}"
}

@test "kubectl failing in the diagnostics as well still fails the hook run" {
    printf '#!/bin/sh\nexit 1\n' > "${BIN}/kubectl"
    run hook "${BATS_TEST_TMPDIR}/job.log"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"=== the newest events of namespace iff"* ]]
}
