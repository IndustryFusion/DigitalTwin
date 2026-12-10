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
# The resources of the KMS deployer's Job (openspec gh-1328-kms-deployer): the
# build of a large package is CPU-bound, so the Job asks for a whole CPU by
# default, and an environment may set other resources.

ROOT="${BATS_TEST_DIRNAME}/../.."
CHART="${ROOT}/helm/charts/kms-deployer"

job_resources() {  # job_resources [helm args]: the container's resources as JSON
    helm template kms-deployer "${CHART}" "$@" \
        | yq -r 'select(.kind == "ConfigMap" and .metadata.name == "kms-deployer-job") | .data[]' \
        | yq -o json '.spec.template.spec.containers[0].resources'
}

@test "the Job asks for one CPU, may use two, and keeps its memory" {
    resources=$(job_resources)
    [ "$(jq -r .requests.cpu <<<"${resources}")" = 1 ]
    [ "$(jq -r .limits.cpu <<<"${resources}")" = 2 ]
    [ "$(jq -r .requests.memory <<<"${resources}")" = 512Mi ]
    [ "$(jq -r .limits.memory <<<"${resources}")" = 2Gi ]
}

@test "the Job's resources are values" {
    resources=$(job_resources --set kmsDeployer.resources.requests.cpu=500m \
        --set kmsDeployer.resources.limits.cpu=4)
    [ "$(jq -r .requests.cpu <<<"${resources}")" = 500m ]
    [ "$(jq -r .limits.cpu <<<"${resources}")" = 4 ]
}

@test "an environment of the platform may set the Job's resources" {
    grep -q 'get "kmsDeployer.resources"' "${ROOT}/helm/values.yaml.gotmpl"
}

@test "the realm's factory-admin scope keeps its role: serviceRole stays under ngsildUpdates" {
    # keycloak-realm.yaml maps .Values.keycloak.ngsildUpdates.serviceRole; the
    # kms-deployer client gets Factory-Admin through the same scope.
    grep -q 'role: {{ .Values.keycloak.ngsildUpdates.serviceRole }}' "${ROOT}/helm/charts/keycloak/templates/keycloak-realm.yaml"
    block=$(awk '/^[A-Za-z]/ { kc = ($0 ~ /^keycloak:/) } kc && /^  ngsildUpdates:/ { on = 1; next }
        on && /^  [A-Za-z#]/ { exit } on' "${ROOT}/helm/values.yaml.gotmpl")
    echo "${block}"
    grep -q '^    serviceRole: scorpio.Factory-Admin' <<<"${block}"
}
