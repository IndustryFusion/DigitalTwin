#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# A failed helmfile apply or sync in test/install-platform.sh says why (#1604):
# the Jobs that have not succeeded, their pods and logs, and the newest
# events. The script runs in a copy of its tree, against stubs for helmfile
# and kubectl; no cluster is touched.

# shellcheck disable=SC2016,SC2028,SC2030,SC2031  # literal stub text; bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

setup() {
    T="${BATS_TEST_TMPDIR}/tree"
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${T}/test" "${T}/helm" "${BIN}"
    cp "${ROOT}/test/install-platform.sh" "${ROOT}/test/install-diagnostics.bash" "${T}/test/"
    printf 'export NAMESPACE=iff\nexport LOCAL_REGISTRY=registry.local\nexport DOCKER_TAG=v0\n' > "${T}/helm/env.sh"
    printf 'environments:\n  default:\n    values: []\n---\nreleases: []\n' > "${T}/helm/helmfile.yaml"
    : > "${LOG}"
    # helmfile fails as helm did in run 50739129236, or succeeds with HELMFILE_OK
    {
        echo '#!/bin/sh'
        echo "echo \"helmfile \$*\" >> '${LOG}'"
        echo '[ -n "${HELMFILE_OK}" ] && exit 0'
        echo "echo 'Error: failed post-install: timed out waiting for the condition' >&2"
        echo 'exit 1'
    } > "${T}/helm/helmfile"
    chmod +x "${T}/helm/helmfile"
    # kubectl: a failed hook Job and a succeeded one; every call is logged
    {
        echo '#!/bin/sh'
        echo "printf 'kubectl %s\\n' \"\$*\" >> '${LOG}'"
        echo 'case "$*" in'
        echo '    *"get jobs --no-headers"*) printf "kms-deployer-policy-wait   <none>\nkeycloak-realm-import      1\nother-job   <none>\n" ;;'
        echo '    *"get jobs -o wide"*) echo "NAME   COMPLETIONS" ;;'
        echo '    *"get job kms-deployer-policy-wait -o jsonpath"*) echo "Failed=True BackoffLimitExceeded: Job has reached the specified backoff limit" ;;'
        echo '    *"get pods -l job-name=kms-deployer-policy-wait -o jsonpath"*) echo "kms-deployer-policy-wait-x Failed"; echo "  policy-wait: {\"terminated\":{\"exitCode\":1,\"reason\":\"Error\"}}" ;;'
        echo '    *"logs -l job-name=kms-deployer-policy-wait"*) echo "[pod/kms-deployer-policy-wait-x] the policy still refuses the chart image" ;;'
        echo '    *"logs -l job-name=other-job"*) echo "SECRET-FROM-OTHER-JOB" ;;'
        echo '    *"get events"*) echo "Warning  BackoffLimitExceeded  job/kms-deployer-policy-wait" ;;'
        echo 'esac'
    } > "${BIN}/kubectl"
    chmod +x "${BIN}/kubectl"
    export PATH="${BIN}:${PATH}"
}

@test "a failed apply prints the failed hook Job, its pods, logs and the events, and fails" {
    cd "${T}/test"
    run bash ./install-platform.sh -c apply -t app=kms-deployer
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"=== helmfile failed: the Jobs of namespace iff that have not succeeded"* ]]
    [[ "${output}" == *"=== Job kms-deployer-policy-wait"* ]]
    [[ "${output}" == *"Failed=True BackoffLimitExceeded: Job has reached the specified backoff limit"* ]]
    [[ "${output}" == *"kms-deployer-policy-wait-x Failed"* ]]
    [[ "${output}" == *'"reason":"Error"'* ]]
    [[ "${output}" == *"the policy still refuses the chart image"* ]]
    [[ "${output}" == *"Warning  BackoffLimitExceeded"* ]]
}

@test "nothing that can carry a secret value is printed: no describe, no yaml, logs only of the platform's hook Jobs" {
    cd "${T}/test"
    run bash ./install-platform.sh -c apply -t app=kms-deployer
    [ "${status}" -ne 0 ]
    # another Job that has not succeeded: its status, not its logs
    [[ "${output}" == *"=== Job other-job"* ]]
    [[ "${output}" != *"SECRET-FROM-OTHER-JOB"* ]]
    run ! grep -E 'kubectl .*(describe| -o yaml| -o json( |$)|logs -l job-name=other-job|secret)' "${LOG}"
}

@test "a succeeded Job is left out, and every call only reads namespace iff" {
    cd "${T}/test"
    run bash ./install-platform.sh -c apply -t app=kms-deployer
    [ "${status}" -ne 0 ]
    [[ "${output}" != *"=== Job keycloak-realm-import"* ]]
    run ! grep -vE '^(helmfile |kubectl -n iff (get|describe|logs) )' "${LOG}"
}

@test "a failed sync says why as well" {
    cd "${T}/test"
    run bash ./install-platform.sh -c sync -t app=kms-deployer
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"=== Job kms-deployer-policy-wait"* ]]
}

@test "a helmfile that succeeds prints no diagnostics" {
    cd "${T}/test"
    HELMFILE_OK=1 run bash ./install-platform.sh -c apply -t app=kms-deployer
    [ "${status}" -eq 0 ]
    [[ "${output}" != *"helmfile failed"* ]]
    run ! grep -q '^kubectl' "${LOG}"
}

@test "kubectl failing as well does not hide helmfile's failure" {
    printf '#!/bin/sh\nexit 1\n' > "${BIN}/kubectl"
    cd "${T}/test"
    run bash ./install-platform.sh -c apply -t app=kms-deployer
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"=== the newest events of namespace iff"* ]]
}
