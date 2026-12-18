#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# An upgrade of the kms-deployer release with a new image tag (#1532): it
# changes the chart's admission policy and starts the build-key hook with the
# new image in the same release. The hook kms-deployer-policy-wait waits until
# the API server admits that image. Two upgrades in a row, each with a tag the
# cluster has not seen, both end as deployed with the build key recorded.
# Without the wait the hook could be refused by the earlier policy; that is a
# race, so a run without the wait may pass by luck.

NAMESPACE=iff
RELEASE=kms-deployer
CHART="${BATS_TEST_DIRNAME}/../../../helm/charts/kms-deployer"

values() { helm -n "${NAMESPACE}" get values "${RELEASE}" -o json; }

setup_file() {
    export ORIGINAL_VERSION
    ORIGINAL_VERSION=$(values | jq -r .mainVersion)
}

teardown_file() {
    helm -n "${NAMESPACE}" upgrade "${RELEASE}" "${CHART}" --reuse-values --set "mainVersion=${ORIGINAL_VERSION}" --wait --timeout 10m >/dev/null || true
}

# retag <tag>: the release's image under a new tag in its registry
retag() {
    local v image
    v=$(values)
    image="$(jq -r .mainRegistry <<<"${v}")/$(jq -r .mainRepo <<<"${v}")/kms-deployer"
    docker pull -q "${image}:${ORIGINAL_VERSION}" >/dev/null
    docker tag "${image}:${ORIGINAL_VERSION}" "${image}:$1"
    docker push -q "${image}:$1" >/dev/null
}

build_key() { kubectl -n "${NAMESPACE}" get configmap kms-deployer-prepared -o jsonpath='{.data.build}' 2>/dev/null; }

# upgrade_to <tag>: the build key is marked stale first, so that only the hook can record it again
upgrade_to() {
    retag "$1"
    kubectl -n "${NAMESPACE}" patch configmap kms-deployer-prepared --type merge -p '{"data":{"build":"stale"}}' >/dev/null 2>&1 || true
    run helm -n "${NAMESPACE}" upgrade "${RELEASE}" "${CHART}" --reuse-values --set "mainVersion=$1" --timeout 10m
    echo "${output}"
    [ "${status}" -eq 0 ]
    [ "$(helm -n "${NAMESPACE}" status "${RELEASE}" -o json | jq -r .info.status)" = deployed ]
    key=$(build_key)
    echo "build key: ${key}"
    [ -n "${key}" ] && [ "${key}" != stale ]
    # the wait's account went with the hooks
    run kubectl -n "${NAMESPACE}" get serviceaccount kms-deployer-policy-wait
    [ "${status}" -ne 0 ]
}

@test "two upgrades in a row with new image tags both end as deployed, with the build key recorded" {
    run_id=$(date +%s)
    upgrade_to "upgrade-${run_id}-a"
    upgrade_to "upgrade-${run_id}-b"
}
