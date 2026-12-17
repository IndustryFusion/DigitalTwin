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
# No unit test reaches a Kubernetes cluster (setup_suite.bash): kubectl and
# helm that would are refused, and a suite ended by a time limit leaves no
# script behind that calls the machine's kubectl.

load setup_suite

@test "the guard refuses kubectl, and KUBECONFIG names no cluster" {
    run kubectl -n iff get pods
    [ "${status}" -eq 97 ]
    [[ "${output}" == *"refused: a unit test may not reach a cluster (kubectl -n iff get pods)"* ]]
    grep -q "kubectl -n iff get pods" "${UNIT_TEST_GUARD}/calls"
    [ ! -s "${KUBECONFIG}" ]
}

@test "helm may render, nothing that reaches a cluster" {
    run helm upgrade --install x ./chart
    [ "${status}" -eq 97 ]
    [[ "${output}" == *"refused"* ]]
    PATH=$(tr ':' '\n' <<<"${PATH}" | grep -vxF "${UNIT_TEST_GUARD}/bin" | paste -sd: -) command -v helm >/dev/null || skip "no helm"
    run helm version --short
    [ "${status}" -eq 0 ]
}

# As on 17 December 2026: a run of the unit tests ended by a time limit in
# shacl-resync.bats. The teardown deleted the kubectl stand-in, the resync's
# SIGTERM handler then marked resync_failed in the ConfigMap of the cluster
# the machine's kubectl pointed to.
@test "the resync suite ended by a time limit leaves no call for a cluster" {
    export TMPDIR="${BATS_TEST_TMPDIR}"
    guard="${TMPDIR}/bats-unit-guard-$(id -u)"
    run timeout -s TERM 15 bats "${BATS_TEST_DIRNAME}/shacl-resync.bats"
    # what the resync still does after the signal
    sleep 15
    echo "refused: $(cat "${guard}/calls" 2>/dev/null)"
    [ -d "${guard}" ]
    [ ! -s "${guard}/calls" ]
}
