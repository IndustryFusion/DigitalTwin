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
# The third-party components the Helm charts install (#1659): no version with a
# non-open license slips in, and the manual's table follows the charts. Against
# a copy of the files that set the versions.

# shellcheck disable=SC2016  # sed expressions
bats_require_minimum_version 1.5.0
ROOT="${BATS_TEST_DIRNAME}/../.."
TOOL="${ROOT}/.github/scripts/third-party-components.py"

setup() {
    COPY="${BATS_TEST_TMPDIR}/repo"
    mkdir -p "${COPY}/docs/operations" "${COPY}/test"
    cp -r "${ROOT}/helm" "${COPY}/"
    cp "${ROOT}/docs/operations/third-party-components.md" "${COPY}/docs/operations/"
    cp "${ROOT}/test/build-local-platform.sh" "${COPY}/test/"
}

check() { python3 "${TOOL}" check --root "${COPY}"; }

@test "the repository passes: every version found, within its bound, and the table as in the charts" {
    run -0 python3 "${TOOL}" check
    [[ "${output}" == *"components, 0 problems"* ]]
}

@test "EMQX 5.9 is refused" {
    sed -i 's/^  imageVersion: .*/  imageVersion: 5.9.0/' "${COPY}/helm/common.yaml"
    run -1 check
    [[ "${output}" == *"EMQX: 5.9.0 is 5.9 or later: EMQX 5.9 and later are under the Business Source License 1.1"* ]]
}

@test "Redis 7.4 is refused, in the chart or in the air-gap list" {
    sed -i 's#redis:7\.2\.[0-9]*#redis:7.4.0#' "${COPY}/helm/charts/redis/templates/redis.yaml" "${COPY}/helm/airgap-deployment/prepare-airgap.bash"
    run -1 check
    [[ "${output}" == *"Redis: 7.4.0 is 7.4 or later"* ]]
}

@test "a floating Redis tag is refused" {
    sed -i 's#redis:7\.2\.[0-9]*#redis:7.2#' "${COPY}/helm/charts/redis/templates/redis.yaml" "${COPY}/helm/airgap-deployment/prepare-airgap.bash"
    run -1 check
    [[ "${output}" == *"Redis: 7.2 is no exact version (x.y.z)"* ]]
}

@test "files that disagree on a version are named" {
    sed -i 's#redis:7\.2\.[0-9]*#redis:7.2.18#' "${COPY}/helm/charts/redis/templates/redis.yaml"
    run -1 check
    [[ "${output}" == *"Redis: the files disagree"* && "${output}" == *"helm/charts/redis/templates/redis.yaml"* ]]
}

@test "a reviewed exception lets a version past its bound, and one without a reason is refused" {
    sed -i 's/^  imageVersion: .*/  imageVersion: 5.9.0/' "${COPY}/helm/common.yaml"
    python3 -c '
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["exceptions"] = [{"name": "EMQX", "version": "5.9.0", "reason": "reviewed: licensed separately"}]
json.dump(d, open(p, "w"))' "${COPY}/helm/third-party-components.json"
    run check
    [[ "${output}" != *"EMQX: 5.9.0 is 5.9 or later"* ]]
    python3 -c '
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["exceptions"][0]["reason"] = " "; json.dump(d, open(p, "w"))' "${COPY}/helm/third-party-components.json"
    run -1 check
    [[ "${output}" == *"an exception without a reason"* ]]
}

@test "a table that differs from the charts is refused" {
    sed -i 's/| Keycloak | [^|]* |/| Keycloak | 25.0.0 |/' "${COPY}/docs/operations/third-party-components.md"
    run -1 check
    [[ "${output}" == *"the manual lacks or differs in: | Keycloak | 26."* ]]
    [[ "${output}" == *"the manual names what the list does not: | Keycloak | 25.0.0 |"* ]]
}

@test "a version that can't be found is a problem, not a pass" {
    sed -i 's/^export ALERTA_VERSION=.*/# no Alerta/' "${COPY}/helm/env.sh"
    run -1 check
    [[ "${output}" == *"Alerta: no version found in helm/env.sh"* ]]
}
