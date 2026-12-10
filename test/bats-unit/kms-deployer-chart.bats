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

# ---------------------------------------------------------------- the current build key (design 15)

hook_job() {  # hook_job [helm args]: the build-key hook Job as JSON
    helm template kms-deployer "${CHART}" "$@" \
        | yq -o json 'select(.kind == "Job" and .metadata.name == "kms-deployer-build-key")'
}

@test "after an install or upgrade, a hook Job records the current build key" {
    job=$(hook_job)
    [ -n "${job}" ]
    jq -e '.metadata.annotations["helm.sh/hook"] == "post-install,post-upgrade"' <<<"${job}"
    jq -e '.metadata.annotations["helm.sh/hook-delete-policy"] | test("before-hook-creation")' <<<"${job}"
    env=$(jq -c '.spec.template.spec.containers[0].env' <<<"${job}")
    jq -e 'any(.[]; .name == "TARGET" and .value == "package")' <<<"${env}"
    jq -e 'any(.[]; .name == "ACTION" and .value == "build-key")' <<<"${env}"
    jq -e 'any(.[]; .name == "REQUESTED_BY" and .value == "helm")' <<<"${env}"
}

@test "the hook Job is the Job template's, so it computes the key the template's Jobs compute" {
    job=$(hook_job)
    template=$(helm template kms-deployer "${CHART}" \
        | yq -r 'select(.kind == "ConfigMap" and .metadata.name == "kms-deployer-job") | .data[]')
    [ "$(jq -c '.spec.template.spec.containers[0] | del(.env)' <<<"${job}")" = \
      "$(jq -c '.spec.template.spec.containers[0] | del(.env)' <<<"${template}")" ]
    [ "$(jq -c '[.spec.template.spec.containers[0].env[] | select(.name != "TARGET" and .name != "ACTION" and .name != "REQUESTED_BY")]' <<<"${job}")" = \
      "$(jq -c '.spec.template.spec.containers[0].env' <<<"${template}")" ]
}

@test "the hook can be switched off" {
    [ -z "$(hook_job --set kmsDeployer.buildKeyHook=false)" ]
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

@test "a caller reads the prepared builds' ConfigMap, and writes none" {
    rules=$(helm template kms-deployer "${CHART}" --set 'kmsDeployer.callers[0].name=xana' \
        | yq -o json 'select(.kind == "Role" and .metadata.name == "kms-deployer-caller") | .rules')
    jq -e 'any(.[]; (.resources | index("configmaps")) and (.resourceNames | index("kms-deployer-prepared"))
        and .verbs == ["get"])' <<<"${rules}"
}

# ------------------------------------------------- the templates' licence headers

@test "no template comments out its first line: a header is not chomped into it" {
    # '#' then '{{- … -}}' joins the comment and the next line ('#apiVersion: v1')
    for f in "${ROOT}"/helm/charts/keycloak/templates/*.yaml "${CHART}"/templates/*; do
        awk -v f="${f}" 'prev ~ /^#/ && $0 ~ /^\{\{-.*-\}\}[[:space:]]*$/ { print f ":" NR; bad = 1 }
            { prev = $0 } END { exit bad }' "${f}"
    done
}

@test "the platform's keycloak release renders the kms-deployer client's Secret with its apiVersion" {
    helmfile=""
    for candidate in "${RENDER_HELMFILE:-}" "${ROOT}/helm/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            helmfile=${candidate}
            break
        fi
    done
    [ -n "${helmfile}" ] || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    secret=$(cd "${ROOT}/helm" && "${helmfile}" -l app=keycloak template 2>/dev/null \
        | yq -o json 'select(.metadata.name == "keycloak-client-secret-kms-deployer" and .kind == "Secret")')
    [ "$(jq -r .apiVersion <<<"${secret}")" = v1 ]
}
