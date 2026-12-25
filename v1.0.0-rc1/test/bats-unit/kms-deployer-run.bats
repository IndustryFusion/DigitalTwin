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
# make flink-deploy / flink-undeploy run the KMS deployer Job
# (semantic-model/shacl2flink/kms_deployer_run.sh, openspec
# gh-1328-kms-deployer): the Job from the chart's template, the package copied
# in, the log followed, the Job's exit code. kubectl and the packer are stubs.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

SCRIPT="${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink/kms_deployer_run.sh"

setup() {
    WORK="$(mktemp -d)"
    export WORK STATE="${WORK}/state" CALLS="${WORK}/calls.log"
    mkdir -p "${WORK}/bin" "${STATE}"
    : > "${CALLS}"
    jq -n '{apiVersion: "batch/v1", kind: "Job", metadata: {name: "TEMPLATE"},
        spec: {backoffLimit: 0, template: {spec: {serviceAccountName: "kms-deployer",
            containers: [{name: "kms-deployer", image: "registry/kms-deployer:v1",
                env: [{name: "HELMFILE_ENVIRONMENT", value: "default"}]}]}}}}' > "${STATE}/template.json"
    cat > "${WORK}/bin/kubectl" <<'EOF'
#!/bin/bash
args="$*"
args=${args#-n iff }
echo "kubectl ${args}" >> "${CALLS}"
case "${args}" in
    "get configmap kms-deployer-job -o jsonpath={.data.job\.json}")
        [ -z "${STUB_NO_CHART:-}" ] || { echo 'Error from server (NotFound)' >&2; exit 1; }
        cat "${STATE}/template.json" ;;
    "create -f -")
        cat > "${STATE}/job.json" ;;
    "get pods -l job-name="*)
        name=$(jq -r .metadata.name "${STATE}/job.json")
        [ "${args}" = "get pods -l job-name=${name} -o jsonpath={.items[0].metadata.name} {.items[0].status.phase}" ] || exit 1
        n=$(( $(cat "${STATE}/polls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "${STATE}/polls"
        if [ "$n" -le 1 ]; then echo " "; else echo "${name}-abcde Running"; fi ;;
    "exec "*"-abcde -c kms-deployer -- mkdir -p /package/incoming") ;;
    "cp "*" iff/"*"-abcde:/package/incoming/package.kms.zip -c kms-deployer")
        [ -z "${STUB_ENDED:-}" ] || { echo 'error: container not found' >&2; exit 1; }
        set -- ${args}
        cp "$2" "${STATE}/copied.kms.zip" ;;
    "exec "*"-abcde -c kms-deployer -- touch /package/incoming/.complete")
        [ -e "${STATE}/copied.kms.zip" ] || { echo "marker before the archive" >&2; exit 1; }
        touch "${STATE}/marker" ;;
    "logs -f "*"-abcde -c kms-deployer")
        echo "2026-12-07T10:00:00Z kms-deployer: deploy started"
        [ -n "${STUB_END_AFTER:-}" ] || echo "kms-deployer result: {\"outcome\":\"x\"}" ;;
    "logs -f "*"-abcde -c kms-deployer --since-time="*)
        echo "followed again" ;;
    "get pod "*"-abcde -o jsonpath={.status.containerStatuses[0].state.terminated.exitCode}")
        # STUB_END_AFTER: the log stream ends early, the container that many polls later
        n=$(( $(cat "${STATE}/ends" 2>/dev/null || echo 0) + 1 )); echo "$n" > "${STATE}/ends"
        [ "$n" -ge "${STUB_END_AFTER:-1}" ] || exit 0
        echo "${STUB_EXIT:-0}" ;;
    *) echo "unexpected kubectl ${args}" >&2; exit 1 ;;
esac
EOF
    cat > "${WORK}/bin/pack" <<'EOF'
#!/bin/bash
echo "pack $*" >> "${CALLS}"
[ -z "${STUB_PACK_FAIL:-}" ] || { echo "not a valid package: x" >&2; exit 2; }
out=${*: -1}
echo archive > "${out}"
echo "${out} sha256:feed"
EOF
    chmod +x "${WORK}/bin/"*
    export PATH="${WORK}/bin:${PATH}" KMS_PACK="${WORK}/bin/pack" NAMESPACE=iff
    export KMS_DEPLOYER_POLL=0.05 KMS_DEPLOYER_POD_TIMEOUT=5
    unset DRY_RUN SHACL_FILE KNOWLEDGE_FILE MODEL_FILE SPARQL_ENGINE SHARED_JOINS
}

teardown() {
    rm -rf "${WORK}"
}

env_of() {  # env_of <name>: its value in the created Job, or "unset"
    jq -r --arg n "$1" '[.spec.template.spec.containers[0].env[] | select(.name == $n) | .value] | first // "unset"' \
        "${STATE}/job.json"
}

@test "make flink-deploy: the Job from the template, the package copied in, the log shown, exit 0" {
    mkdir "${WORK}/pkg"
    export SHARED_JOINS=true NOT_PASSED=x
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(env_of TARGET)" = validation ]
    [ "$(env_of ACTION)" = deploy ]
    [ "$(env_of PACKAGE_SOURCE)" = copy ]
    [ "$(env_of SHARED_JOINS)" = true ]
    [ "$(env_of NOT_PASSED)" = unset ]
    [ "$(env_of HELMFILE_ENVIRONMENT)" = default ]
    [[ "$(jq -r .metadata.name "${STATE}/job.json")" == kms-deployer-validation-deploy-* ]]
    [ "$(cat "${STATE}/copied.kms.zip")" = archive ]
    [ -e "${STATE}/marker" ]
    grep -q "^pack ${WORK}/pkg " "${CALLS}"
    [[ "${output}" == *"kms-deployer: deploy started"* ]]
    [[ "${output}" == *"kms-deployer result: "* ]]
}

@test "the Job's exit code is make's" {
    mkdir "${WORK}/pkg"
    export STUB_EXIT=3
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    [ "$status" -eq 3 ]
}

@test "the deploy's timeouts reach the Job: RESYNC_* and VALIDATION_*, not the host's Kafka address" {
    mkdir "${WORK}/pkg"
    export RESYNC_PROCESSED_TIMEOUT=1 VALIDATION_START_TIMEOUT=1200 KAFKA_BOOTSTRAP=localhost:9092
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    [ "$status" -eq 0 ]
    [ "$(env_of RESYNC_PROCESSED_TIMEOUT)" = 1 ]
    [ "$(env_of VALIDATION_START_TIMEOUT)" = 1200 ]
    [ "$(env_of KAFKA_BOOTSTRAP)" = unset ]
}

@test "a log stream that ends while the Job runs is followed again, and the Job's exit code is make's" {
    mkdir "${WORK}/pkg"
    export STUB_END_AFTER=4 STUB_EXIT=3
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    echo "${output}"
    [ "$status" -eq 3 ]
    [[ "${output}" == *"followed again"* ]]
    [ "$(grep -c -- '--since-time=' "${CALLS}")" -ge 1 ]
}

@test "a Job that does not end: make gives up after the template's deadline" {
    mkdir "${WORK}/pkg"
    jq '.spec.activeDeadlineSeconds = 1' "${STATE}/template.json" > "${STATE}/t" && mv "${STATE}/t" "${STATE}/template.json"
    export STUB_END_AFTER=1000000 KMS_DEPLOYER_END_MARGIN=1
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    echo "${output}"
    [ "$status" -eq 1 ]
    [[ "${output}" == *"did not end"* ]]
}

@test "the e2e files: packed as one package from SHACL, KNOWLEDGE and MODEL" {
    export SHACL_FILE=/s.ttl KNOWLEDGE_FILE=/k.ttl MODEL_FILE=/m.jsonld
    run bash "${SCRIPT}" validation deploy ""
    echo "${output}"
    [ "$status" -eq 0 ]
    grep -q "^pack --shacl /s.ttl --knowledge /k.ttl --model /m.jsonld " "${CALLS}"
}

@test "make flink-undeploy: no package, nothing copied" {
    run bash "${SCRIPT}" validation undeploy
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(env_of ACTION)" = undeploy ]
    [ "$(env_of PACKAGE_SOURCE)" = unset ]
    [ "$(grep -c '^kubectl cp ' "${CALLS}")" -eq 0 ]
    [ "$(grep -c '^pack ' "${CALLS}")" -eq 0 ]
}

@test "a dry run is passed on" {
    mkdir "${WORK}/pkg"
    export DRY_RUN=true
    run bash "${SCRIPT}" model import "${WORK}/pkg"
    [ "$status" -eq 0 ]
    [ "$(env_of DRY_RUN)" = true ]
    [ "$(env_of TARGET)" = model ]
}

@test "a model import: the package copied in like a deploy" {
    mkdir "${WORK}/pkg"
    run bash "${SCRIPT}" model import "${WORK}/pkg"
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(env_of ACTION)" = import ]
    [ "$(env_of PACKAGE_SOURCE)" = copy ]
    [ "$(cat "${STATE}/copied.kms.zip")" = archive ]
    [ -e "${STATE}/marker" ]
}

@test "the model takes only import, the validation only deploy and undeploy" {
    run bash "${SCRIPT}" model deploy /x
    [ "$status" -eq 2 ]
    run bash "${SCRIPT}" model undeploy
    [ "$status" -eq 2 ]
    run bash "${SCRIPT}" validation import /x
    [ "$status" -eq 2 ]
    [ "$(grep -c '^kubectl create' "${CALLS}")" -eq 0 ]
}

@test "who asked: REQUESTED_BY, or make on this host" {
    run bash "${SCRIPT}" validation undeploy
    [[ "$(env_of REQUESTED_BY)" == make@* ]]
    export REQUESTED_BY=alice
    run bash "${SCRIPT}" validation undeploy
    [ "$(env_of REQUESTED_BY)" = alice ]
}

@test "without the chart: says to install it, creates nothing" {
    export STUB_NO_CHART=1
    run bash "${SCRIPT}" validation undeploy
    echo "${output}"
    [ "$status" -ne 0 ]
    [[ "${output}" == *"install the kms-deployer chart"* ]]
    [ "$(grep -c '^kubectl create' "${CALLS}")" -eq 0 ]
}

@test "a package that is not valid: nothing is created" {
    mkdir "${WORK}/pkg"
    export STUB_PACK_FAIL=1
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    [ "$status" -eq 3 ]
    [ "$(grep -c '^kubectl create' "${CALLS}")" -eq 0 ]
}

@test "an unknown target or action is refused" {
    run bash "${SCRIPT}" everything deploy /x
    [ "$status" -eq 2 ]
    run bash "${SCRIPT}" validation redeploy /x
    [ "$status" -eq 2 ]
}

@test "a Job that ends before the archive is in: its exit code, not kubectl's" {
    mkdir "${WORK}/pkg"
    export STUB_ENDED=1 STUB_EXIT=4
    run bash "${SCRIPT}" validation deploy "${WORK}/pkg"
    echo "${output}"
    [ "$status" -eq 4 ]
    [[ "${output}" == *"the Job ended before the package was copied in"* ]]
}

@test "the build key after an image-only update: a package build-key Job, nothing copied" {
    run bash "${SCRIPT}" package build-key
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(env_of TARGET)" = package ]
    [ "$(env_of ACTION)" = build-key ]
    [ "$(env_of PACKAGE_SOURCE)" = unset ]
    [[ "$(jq -r .metadata.name "${STATE}/job.json")" == kms-deployer-package-build-key-* ]]
    [ "$(grep -c '^kubectl cp ' "${CALLS}")" -eq 0 ]
    [ "$(grep -c '^pack ' "${CALLS}")" -eq 0 ]
    export STUB_EXIT=1
    run bash "${SCRIPT}" package build-key
    [ "$status" -eq 1 ]
}

@test "make kms-deployer-build-key runs the build-key Job" {
    run make -s -C "${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink" kms-deployer-build-key
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(env_of TARGET)" = package ]
    [ "$(env_of ACTION)" = build-key ]
    [ "$(grep -c '^pack ' "${CALLS}")" -eq 0 ]
}

@test "the package target takes only build-key, without a package or a dry run" {
    run bash "${SCRIPT}" package verify /x
    [ "$status" -eq 2 ]
    run bash "${SCRIPT}" package build-key /x
    [ "$status" -eq 2 ]
    export DRY_RUN=true
    run bash "${SCRIPT}" package build-key
    [ "$status" -eq 2 ]
    [ "$(grep -c '^kubectl create' "${CALLS}")" -eq 0 ]
}
