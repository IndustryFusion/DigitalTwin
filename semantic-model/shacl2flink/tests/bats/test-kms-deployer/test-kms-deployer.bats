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
# The KMS deployer Job on a platform (openspec gh-1328-kms-deployer,
# contracts/kms-deployer): the chart, the admission policy, a deploy through
# make, its result, a dry run, the Lease and the undeploy. Runs in the
# flink-deploy shard after test-shacl-flink-deploy, on a platform with no
# validation deployed; the tests build on each other in file order.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

NAMESPACE=${NAMESPACE:-iff}
SHACL2FLINK=$(cd "${BATS_TEST_DIRNAME}/../../.." && pwd)
E2E_KMS=${E2E_KMS:-${SHACL2FLINK}/tests/e2e-kms}

setup_file() {
    export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-3600}
}

kube() {
    kubectl -n "${NAMESPACE}" "$@"
}

# run_deployer <log> <target> <action> [package]: the wrapper make runs, with
# the e2e files; prints nothing, leaves the Job's name in ${BATS_FILE_TMPDIR}/job
run_deployer() {
    local log=$1 rc=0
    shift
    SHACL_FILE="${E2E_KMS}/shacl.ttl" KNOWLEDGE_FILE="${E2E_KMS}/knowledge.ttl" \
        MODEL_FILE="${E2E_KMS}/model-instance.jsonld" NAMESPACE="${NAMESPACE}" \
        "${SHACL2FLINK}/kms_deployer_run.sh" "$@" > "${log}" 2>&1 || rc=$?
    grep -o 'the Job [a-z0-9-]* deploys' "${log}" | awk '{ print $3 }' > "${BATS_FILE_TMPDIR}/job"
    # as comments: the Job's own bats lines would break this suite's TAP stream
    tail -20 "${log}" | sed 's/^/# /' >&3
    return "${rc}"
}

termination_message() {  # of the last Job
    kube get pods -l "job-name=$(cat "${BATS_FILE_TMPDIR}/job")" \
        -o jsonpath='{.items[0].status.containerStatuses[0].state.terminated.message}'
}

# a Job of the template with one thing changed, created as a server dry run
admitted() {  # admitted <jq filter>
    kube get configmap kms-deployer-job -o jsonpath='{.data.job\.json}' \
        | jq ".metadata.name = \"kms-deployer-admission-test\" | $1" \
        | kube create --dry-run=server -f - 2>&1
}

lease() {  # lease <target> <holder> <renewTime>: replaces the Lease a deploy released
    kube delete lease "kms-deployer-$1" --ignore-not-found
    kube create -f - <<EOF
apiVersion: coordination.k8s.io/v1
kind: Lease
metadata:
  name: kms-deployer-$1
spec:
  holderIdentity: "$2"
  leaseDurationSeconds: 60
  acquireTime: "$3"
  renewTime: "$3"
EOF
}

@test "the chart: the Job template, the ServiceAccount, the Roles and the admission policy" {
    kube get configmap kms-deployer-job -o jsonpath='{.data.job\.json}' | jq -e '.kind == "Job"'
    kube get serviceaccount kms-deployer
    kube get role kms-deployer kms-deployer-caller
    kubectl get validatingadmissionpolicy "kms-deployer-${NAMESPACE}"
    run kubectl auth can-i create pods/portforward -n "${NAMESPACE}" --as "system:serviceaccount:${NAMESPACE}:kms-deployer"
    [ "${output}" = no ]
}

@test "what the deployer may not do: list namespaces, create ClusterRoles, read another namespace's Secrets" {
    # The answer only: for a cluster-scoped resource kubectl also warns on
    # stderr that it is not namespace scoped.
    can_i() {
        kubectl auth can-i "$@" --as "system:serviceaccount:${NAMESPACE}:kms-deployer" 2>/dev/null || true
    }
    namespaces=$(can_i list namespaces)
    clusterroles=$(can_i create clusterroles)
    secrets=$(can_i get secrets -n kube-system)
    echo "list namespaces: ${namespaces}, create clusterroles: ${clusterroles}, kube-system secrets: ${secrets}"
    [ "${namespaces}" = no ]
    [ "${clusterroles}" = no ]
    [ "${secrets}" = no ]
}

@test "make kms-deployer-build-key: the Job records the image's build key, takes no Lease" {
    log="${BATS_FILE_TMPDIR}/build-key.log" rc=0
    make -s -C "${SHACL2FLINK}" kms-deployer-build-key NAMESPACE="${NAMESPACE}" > "${log}" 2>&1 || rc=$?
    tail -20 "${log}" | sed 's/^/# /' >&3
    [ "${rc}" -eq 0 ]
    grep -o 'the Job [a-z0-9-]* deploys' "${log}" | awk '{ print $3 }' > "${BATS_FILE_TMPDIR}/job"
    message=$(termination_message)
    echo "${message}"
    jq -e '.outcome == "succeeded" and .target == "package" and .action == "build-key" and (.build | length > 0)' <<<"${message}"
    [ "$(kube get configmap kms-deployer-prepared -o jsonpath='{.data.build}')" = "$(jq -r .build <<<"${message}")" ]
    [ "$(grep -c 'kms-deployer: lease started' "${log}")" -eq 0 ]
}

@test "the admission policy: the template is admitted, another image, a hostPath or a second container is not" {
    run admitted '.'
    echo "${output}"
    [ "${status}" -eq 0 ]
    run admitted '.spec.template.spec.containers[0].image = "busybox"'
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"runs only the image of its chart"* ]]
    run admitted '.spec.template.spec.volumes += [{"name": "host", "hostPath": {"path": "/"}}]'
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"emptyDir and projected volumes only"* ]]
    run admitted '.spec.template.spec.containers += [{"name": "other", "image": "busybox"}]'
    [ "${status}" -ne 0 ]
}

@test "make flink-deploy runs the Job: the validation runs, the fingerprint names the package" {
    run_deployer "${BATS_FILE_TMPDIR}/deploy.log" validation deploy
    [ -s "${BATS_FILE_TMPDIR}/job" ]
    grep -q 'kms-deployer: deploy started' "${BATS_FILE_TMPDIR}/deploy.log"
    [ "$(kube get configmap shacl-validation-fingerprint -o jsonpath='{.data.package\.name}')" = adhoc ]
    [[ "$(kube get configmap shacl-validation-fingerprint -o jsonpath='{.data.package\.digest}')" == sha256:* ]]
    [ "$(kube get beamsqlstatementset shacl-validation -o jsonpath='{.status.state}')" = RUNNING ]
}

@test "the result: the termination message, at most 4096 bytes, the same as the log's last result" {
    message=$(termination_message)
    echo "${message}"
    [ "${#message}" -le 4096 ]
    jq -e '.contract == 1 and .outcome == "succeeded" and .target == "validation" and .action == "deploy"' <<<"${message}"
    jq -e '.validation.decision == "replace" or .validation.decision == "unchanged"' <<<"${message}"
    logged=$(grep '^kms-deployer result: ' "${BATS_FILE_TMPDIR}/deploy.log" | tail -1)
    [ "$(jq -c .package <<<"${logged#kms-deployer result: }")" = "$(jq -c .package <<<"${message}")" ]
    [ "$(kube get lease kms-deployer-validation -o jsonpath='{.spec.holderIdentity}' 2>/dev/null)" = "" ]
}

@test "a dry run of the same package: unchanged, and nothing changes" {
    before=$(kube get beamsqlstatementset shacl-validation -o jsonpath='{.status.job_id}')
    DRY_RUN=true run_deployer "${BATS_FILE_TMPDIR}/dry.log" validation deploy
    jq -e '.dryRun == true and .validation.decision == "unchanged"' <<<"$(termination_message)"
    [ "$(kube get beamsqlstatementset shacl-validation -o jsonpath='{.status.job_id}')" = "${before}" ]
}

@test "a deploy while another holds the Lease: busy (exit 4), naming the holder" {
    holder="kms-deployer-other/$(kube get pods -l strimzi.io/name=my-cluster-kafka -o jsonpath='{.items[0].metadata.name}')"
    lease validation "${holder}" "$(date -u +%Y-%m-%dT%H:%M:%S.000000Z)"
    rc=0
    DRY_RUN=true run_deployer "${BATS_FILE_TMPDIR}/busy.log" validation deploy || rc=$?
    kube delete lease kms-deployer-validation
    [ "${rc}" -eq 4 ]
    jq -e --arg h "${holder}" '.outcome == "busy" and .lease.holder == $h' <<<"$(termination_message)"
}

@test "a stale Lease of a pod that is gone is taken over" {
    lease validation "kms-deployer-gone/kms-deployer-gone-abcde" "2026-01-01T00:00:00.000000Z"
    DRY_RUN=true run_deployer "${BATS_FILE_TMPDIR}/stale.log" validation deploy
    grep -q 'took over the stale Lease of kms-deployer-gone/kms-deployer-gone-abcde' "${BATS_FILE_TMPDIR}/stale.log"
    jq -e '.lease.tookOverFrom == "kms-deployer-gone/kms-deployer-gone-abcde"' <<<"$(termination_message)"
}

@test "a package that is not valid: refused on the laptop, no Job" {
    mkdir -p "${BATS_FILE_TMPDIR}/broken"
    printf 'name: broken\nversion: 0.0.1\nformat: 1\n' > "${BATS_FILE_TMPDIR}/broken/kms.yaml"
    jobs_before=$(kube get jobs -l app=kms-deployer -o name | wc -l)
    rc=0
    NAMESPACE="${NAMESPACE}" "${SHACL2FLINK}/kms_deployer_run.sh" validation deploy "${BATS_FILE_TMPDIR}/broken" || rc=$?
    [ "${rc}" -eq 3 ]
    [ "$(kube get jobs -l app=kms-deployer -o name | wc -l)" -eq "${jobs_before}" ]
}

@test "make flink-undeploy runs the Job: no validation and no fingerprint are left" {
    run_deployer "${BATS_FILE_TMPDIR}/undeploy.log" validation undeploy
    jq -e '.outcome == "succeeded" and .action == "undeploy"' <<<"$(termination_message)"
    [ -z "$(kube get beamsqlstatementset shacl-validation --ignore-not-found -o name)" ]
    [ -z "$(kube get configmap shacl-validation-fingerprint --ignore-not-found -o name)" ]
}
