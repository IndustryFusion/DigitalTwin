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

# ---------------------------------------------------------------- the upgrade's wait for the policy (#1532)

rendered() { helm template kms-deployer "${CHART}" -n iff "$@"; }

@test "before the build-key hook, a hook Job waits until the policy admits the chart's image, with an account of the hooks only" {
    out=$(rendered)
    order=$(yq -N 'select(.metadata.annotations."helm.sh/hook") | .metadata.annotations."helm.sh/hook-weight" + " " + .kind + "/" + .metadata.name' <<<"${out}" | sort -n | tr '\n' ',')
    [ "${order}" = "-10 Role/kms-deployer-policy-wait,-10 RoleBinding/kms-deployer-policy-wait,-10 ServiceAccount/kms-deployer-policy-wait,-5 Job/kms-deployer-policy-wait,0 Job/kms-deployer-build-key," ]
    # the account and its right go with the hooks
    for kind in ServiceAccount Role RoleBinding Job; do
        policy=$(yq -N "select(.kind == \"${kind}\" and .metadata.name == \"kms-deployer-policy-wait\") | .metadata.annotations.\"helm.sh/hook-delete-policy\"" <<<"${out}")
        [ "${policy}" = "before-hook-creation,hook-succeeded" ]
    done
    [ "$(yq -N -o json 'select(.kind == "Role" and .metadata.name == "kms-deployer-policy-wait") | .rules' <<<"${out}" | jq -c .)" = '[{"apiGroups":["batch"],"resources":["jobs"],"verbs":["create"]}]' ]
}

@test "the wait dry-runs the build-key Job itself, under another name" {
    out=$(rendered --set mainVersion=v9)
    probe=$(yq -N 'select(.kind == "Job" and .metadata.name == "kms-deployer-policy-wait") | .spec.template.spec.containers[0].env[] | select(.name == "PROBE") | .value' <<<"${out}")
    hook=$(yq -N -o json 'select(.kind == "Job" and .metadata.name == "kms-deployer-build-key") | del(.metadata.annotations) | .metadata.name = "kms-deployer-policy-probe"' <<<"${out}")
    [ "$(jq -cS . <<<"${probe}")" = "$(jq -cS . <<<"${hook}")" ]
    jq -e '.spec.template.spec.containers[0].image | endswith("/kms-deployer:v9")' <<<"${probe}"
}

# The dry run is sent by another account than helm's request: it tests the same
# path only while the policy decides by the Job, never by who sends it.
@test "the deployer's policy decides by the Job alone, so the dry run passes the expressions helm's request passes" {
    run bash -c "helm template kms-deployer '${CHART}' -n iff | yq -N 'select(.kind == \"ValidatingAdmissionPolicy\" and .metadata.name == \"kms-deployer-iff\") | .spec' | grep -c 'request\.'"
    [ "${output}" = 0 ]
}

@test "the wait's account may only dry-run: a policy refuses every other request of it" {
    out=$(rendered)
    policy=$(yq -N -o json 'select(.kind == "ValidatingAdmissionPolicy" and .metadata.name == "kms-deployer-policy-wait-iff")' <<<"${out}")
    jq -e '.spec.matchConditions[0].expression | contains("system:serviceaccount:iff:kms-deployer-policy-wait")' <<<"${policy}"
    jq -e '.spec.validations == [{"expression": "request.dryRun", "message": "kms-deployer-policy-wait only dry-runs the build-key Job"}]' <<<"${policy}"
    jq -e '.metadata.annotations == null' <<<"${policy}"  # not a hook: in force before the hooks run
    [ "$(yq -N 'select(.kind == "ValidatingAdmissionPolicyBinding" and .metadata.name == "kms-deployer-policy-wait-iff") | .spec.validationActions[0]' <<<"${out}")" = Deny ]
}

# wait_script <kubectl stub>: runs the wait's script with a stub kubectl
wait_script() {
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/bash\n%s\n' "$1" > "${BATS_TEST_TMPDIR}/bin/kubectl"
    chmod +x "${BATS_TEST_TMPDIR}/bin/kubectl"
    script=$(rendered | yq -N 'select(.kind == "Job" and .metadata.name == "kms-deployer-policy-wait") | .spec.template.spec.containers[0].args[0]')
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" WAIT_SECONDS=3 PROBE='{}' run timeout 60 bash -c "${script}"
}

REFUSED="echo \"jobs.batch \\\"kms-deployer-policy-probe\\\" is forbidden: ValidatingAdmissionPolicy 'kms-deployer-iff' with binding 'kms-deployer-iff' denied request: the KMS deployer runs only the image of its chart, r/ibn40/kms-deployer:old\" >&2; exit 1"

@test "the wait goes on while the API server applies the earlier policy, and ends once it admits the image" {
    wait_script "n=\$(cat '${BATS_TEST_TMPDIR}/n' 2>/dev/null || echo 0); echo \$((n+1)) > '${BATS_TEST_TMPDIR}/n'; if [ \$n -lt 1 ]; then ${REFUSED}; fi; echo job.batch/kms-deployer-policy-probe"
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"still applies the earlier policy"* ]]
    [[ "${output}" == *"admits the chart's image"* ]]
}

@test "the wait fails, naming the policy, when it still refuses the image after its time" {
    wait_script "${REFUSED}"
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"the policy kms-deployer-iff still refuses the chart's image after 3 s"* ]]
}

@test "the wait fails at once on any other refusal" {
    wait_script 'echo "error: jobs.batch is forbidden: User cannot create resource" >&2; exit 1'
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"failed for another reason"* ]]
    [[ "${output}" != *"still applies"* ]]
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
