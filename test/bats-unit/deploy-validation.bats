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
# The deploy of a validation (semantic-model/shacl2flink/deploy_validation.sh,
# #1165): the fingerprint, and the choice between keeping the running job and
# replacing the validation through the resync. kubectl, curl (Flink),
# helmfile, make and the resync are stubs; every call is logged in order.

# shellcheck disable=SC2030,SC2031,SC2154  # per-test env is test-local; bats sets stderr

bats_require_minimum_version 1.5.0

SRC="${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink"

setup() {
    WORK="$(mktemp -d)"
    export WORK
    export STATE="${WORK}/state"
    export CALLS="${WORK}/calls.log"
    mkdir -p "${WORK}/bin" "${STATE}" "${WORK}/sf/output" "${WORK}/helm"
    : > "${CALLS}"
    cp "${SRC}/deploy_validation.sh" "${SRC}/validation_job.sh" "${WORK}/sf/"

    # the resync: replaces the statementset's job, as REPLACE=package does
    cat > "${WORK}/sf/shacl_resync.sh" <<'EOF'
#!/bin/bash
echo "resync REPLACE=${REPLACE} RESYNC_INSTALL_TABLES=${RESYNC_INSTALL_TABLES:-} RESYNC_INSTALL=${RESYNC_INSTALL}" >> "${CALLS}"
[ -z "${STUB_RESYNC_FAIL:-}" ] || exit 1
echo "ss-new" > "${STATE}/ss_job"
echo RUNNING > "${STATE}/ss_state"
EOF
    cat > "${WORK}/bin/kubectl" <<'EOF'
#!/bin/bash
args="$*"
args=${args#-n iff }
case "${args}" in
    "port-forward "*) exec sleep 600 3>&- ;;
esac
echo "kubectl ${args}" >> "${CALLS}"
case "${args}" in
    "get configmap shacl-validation-fingerprint --ignore-not-found -o json")
        [ ! -e "${STATE}/fp" ] || jq -n --arg f "$(cat "${STATE}/fp")" --arg j "$(cat "${STATE}/fp_job")" \
            --argjson kept "$(awk '/^  [^ ]+: / { k = $1; sub(/:$/, "", k); print k "\t" $2 }' \
                "${STATE}/fp.yaml" 2>/dev/null | jq -R -s 'split("\n") | map(select(. != "") | split("\t")
                | {(.[0]): .[1]}) | add // {}')" \
            '{data: ($kept + {fingerprint: $f, job: $j})}' ;;
    "delete configmap shacl-validation-fingerprint --ignore-not-found")
        rm -f "${STATE}/fp" "${STATE}/fp_job" "${STATE}/fp.yaml" ;;
    "create configmap shacl-validation-fingerprint --from-literal=fingerprint="*)
        printf 'data:\n'
        for a in "$@"; do
            case "$a" in --from-literal=*) kv=${a#--from-literal=}; printf '  %s: %s\n' "${kv%%=*}" "${kv#*=}" ;; esac
        done ;;
    "apply -f -")
        [ -z "${STUB_APPLY_FAIL:-}" ] || exit 1
        y=$(cat)
        echo "$y" > "${STATE}/fp.yaml"
        awk '$1 == "fingerprint:" { print $2 }' <<<"$y" > "${STATE}/fp"
        awk '$1 == "job:" { print $2 }' <<<"$y" > "${STATE}/fp_job" ;;
    "get beamsqlstatementset shacl-validation --ignore-not-found -o name")
        [ ! -e "${STATE}/ss_job" ] || echo "beamsqlstatementset.industry-fusion.com/shacl-validation" ;;
    "get beamsqlstatementset shacl-validation -o jsonpath={.status.state} {.status.job_id}")
        [ -e "${STATE}/ss_job" ] || exit 1
        echo "$(cat "${STATE}/ss_state") $(cat "${STATE}/ss_job")" ;;
    "get beamsqlstatementset shacl-validation -o jsonpath={.status.job_id}")
        cat "${STATE}/ss_job" ;;
    *) exit 1 ;;
esac
EOF
    cat > "${WORK}/bin/curl" <<'EOF'
#!/bin/bash
out=/dev/null
while [ $# -gt 0 ]; do
    case "$1" in
        -o) out=$2; shift ;;
        -w|-m|-X|-H|--data-binary) shift ;;
        http*) url=$1 ;;
    esac
    shift
done
path=/${url#http://*/}
answer() { printf '%s' "$2" > "${out}"; printf '%s' "$1"; }
case "${path}" in
    /config) answer 200 '{}' ;;
    /jobs/overview)
        tasks=5
        [ -z "${STUB_TASKS_DOWN:-}" ] || tasks=4
        answer 200 "$(printf '{"jobs":[{"jid":"%s","state":"RUNNING","tasks":{"running":%s,"total":5}}]}' \
            "$(cat "${STATE}/ss_job" 2>/dev/null)" "$tasks")" ;;
    *) answer 404 '{}' ;;
esac
EOF
    cat > "${WORK}/helm/helmfile" <<'EOF'
#!/bin/bash
echo "helmfile $*" >> "${CALLS}"
case "$*" in
    *" template") cat "${STATE}/render" ;;
    *" apply") ;;
    *) exit 1 ;;
esac
EOF
    cat > "${WORK}/bin/make" <<'EOF'
#!/bin/bash
echo "make $*" >> "${CALLS}"
EOF
    chmod +x "${WORK}/bin/"* "${WORK}/helm/helmfile" "${WORK}/sf/"*.sh
    export PATH="${WORK}/bin:${PATH}"

    # a deployed validation with the job ss-0 running with all its tasks
    echo "rendered release v1" > "${STATE}/render"
    local f
    for f in rdf ngsild shacl-constraints; do echo "INSERT ${f} 1" > "${WORK}/sf/output/${f}.postgres"; done
    echo ss-0 > "${STATE}/ss_job"
    echo RUNNING > "${STATE}/ss_state"
    export HELM_TOP="${WORK}/helm" OUTPUTDIR="${WORK}/sf/output" MAKE=make
    export VALIDATION_POLL=0.1 VALIDATION_CONNECT_TIMEOUT=2
}

teardown() {
    rm -rf "${WORK}"
}

calls() {
    grep -c -F -- "$1" "${CALLS}" || true
}

line() {
    local n
    n=$(grep -n -m1 -F -- "$1" "${CALLS}" | cut -d: -f1)
    echo "${n:-0}"
}

deploy() {
    run --separate-stderr bash "${WORK}/sf/deploy_validation.sh"
    echo "${output}"
    echo "${stderr}"
}

# keep_current: the kept fingerprint is the one of what would be deployed now,
# written for the job ss-0
keep_current() {
    deploy
    [ "$status" -eq 0 ]
    : > "${CALLS}"
    echo ss-0 > "${STATE}/ss_job"
    echo ss-0 > "${STATE}/fp_job"
}

fingerprint_of_run() {
    grep -o 'fingerprint of the validation to deploy: [0-9a-f]*' <<<"$1" | awk '{ print $NF }'
}

# ---------------------------------------------------------------- the fingerprint

@test "the fingerprint: the same rendering and tables give the same value" {
    deploy
    first=$(fingerprint_of_run "${output}")
    deploy
    [ "$(fingerprint_of_run "${output}")" = "${first}" ]
    [ ${#first} -eq 64 ]
}

@test "the fingerprint: one changed constraint row or one changed rendered value gives another" {
    deploy
    first=$(fingerprint_of_run "${output}")
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    deploy
    second=$(fingerprint_of_run "${output}")
    [ "${second}" != "${first}" ]
    echo "rendered release v1, checkpoint interval changed" > "${STATE}/render"
    deploy
    [ "$(fingerprint_of_run "${output}")" != "${second}" ]
}

@test "the fingerprint is rendered by helmfile with the shacl release" {
    deploy
    [ "$(calls "helmfile -f helmfile-shacl.yaml template")" -ge 1 ]
}

# ---------------------------------------------------------------- unchanged

@test "unchanged: the same fingerprint for the running job keeps it and writes no table" {
    keep_current
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"unchanged: the job ss-0 keeps running, no table is written"* ]]
    [ "$(calls "resync")" -eq 0 ]
    [ "$(calls "deploy-install")" -eq 0 ]
    [ "$(calls "submit-postgres-tables")" -eq 0 ]
    [ "$(calls "delete configmap")" -eq 0 ]
    [ "$(line "helmfile -f helmfile-shacl.yaml apply")" -gt 0 ]
    [ "$(line "make fuseki-deploy-kms")" -lt "$(line "make restart-connect")" ]
    [ "$(cat "${STATE}/ss_job")" = ss-0 ]
}

# ---------------------------------------------------------------- replace

@test "replace: a changed package deletes the fingerprint, resyncs with the install, then keeps the new one" {
    keep_current
    old=$(cat "${STATE}/fp")
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: the validation to deploy differs from the deployed one"* ]]
    [ "$(line "delete configmap shacl-validation-fingerprint")" -lt "$(line "resync REPLACE=package RESYNC_INSTALL_TABLES=make deploy-install-tables RESYNC_INSTALL=make deploy-install-chart")" ]
    [ "$(line "resync REPLACE=package")" -lt "$(line "make fuseki-deploy-kms")" ]
    [ "$(line "make fuseki-deploy-kms")" -lt "$(line "apply -f -")" ]
    [ "$(cat "${STATE}/fp_job")" = ss-new ]
    [ "$(cat "${STATE}/fp")" != "${old}" ]
    [ "$(calls "make restart-connect")" -eq 0 ]
    [ "$(calls "helmfile -f helmfile-shacl.yaml apply")" -eq 0 ]
}

@test "replace: no fingerprint kept" {
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: no fingerprint is kept"* ]]
    [ "$(calls "resync REPLACE=package")" -eq 1 ]
}

@test "replace: a fingerprint kept for another job" {
    keep_current
    echo ss-other > "${STATE}/fp_job"
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: the kept fingerprint belongs to the job ss-other, not to the running ss-0"* ]]
    [ "$(calls "resync REPLACE=package")" -eq 1 ]
}

@test "replace: no statementset deployed" {
    keep_current
    rm -f "${STATE}/ss_job"
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: no validation job runs with all its tasks"* ]]
    [ "$(calls "resync REPLACE=package")" -eq 1 ]
}

@test "replace: a job that doesn't run with all its tasks" {
    keep_current
    export STUB_TASKS_DOWN=1
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: no validation job runs with all its tasks"* ]]
    [ "$(calls "resync REPLACE=package")" -eq 1 ]
}

@test "replace: a failed resync keeps no fingerprint and names the deploy" {
    keep_current
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    export STUB_RESYNC_FAIL=1
    deploy
    [ "$status" -ne 0 ]
    [[ "${stderr}" == *"the resync with the new package failed"*"run make flink-deploy again"* ]]
    [ ! -e "${STATE}/fp" ]
    [ "$(calls "make fuseki-deploy-kms")" -eq 0 ]
}

@test "replace: after an interrupted replacement the same package replaces again" {
    keep_current
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    export STUB_RESYNC_FAIL=1
    deploy
    [ "$status" -ne 0 ]
    unset STUB_RESYNC_FAIL
    : > "${CALLS}"
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"replace: no fingerprint is kept"* ]]
    [ "$(calls "resync REPLACE=package")" -eq 1 ]
}

@test "a missing table file fails before anything is changed" {
    rm -f "${WORK}/sf/output/rdf.postgres"
    deploy
    [ "$status" -ne 0 ]
    [[ "${stderr}" == *"rdf.postgres is missing: run make helm first"* ]]
    [ "$(calls "resync")" -eq 0 ]
    [ "$(calls "delete configmap")" -eq 0 ]
}

# ---------------------------------------------------------------- the Makefile, read as text

rule_of() {  # rule_of <target>: its rule line and recipe
    awk -v t="$1:" '$1 == t { on = 1; print; next } on && /^\t/ { print; next } on { exit }' "${SRC}/Makefile"
}

@test "make helm writes no table" {
    run rule_of helm
    [[ "${output}" == *"helm: build"* ]]
    [[ "${output}" != *"submit-postgres-tables"* ]]
}

@test "the install writes the tables, then syncs the release, not applies it" {
    run rule_of deploy-install
    [[ "${output}" == *"deploy-install-tables"* ]]
    [[ "${output}" == *"deploy-install-chart"* ]]
    run rule_of deploy-install-tables
    [[ "${output}" == *"make submit-postgres-tables"* ]]
    [[ "${output}" != *"helmfile"* ]]
    run rule_of deploy-install-chart
    [[ "${output}" != *"submit-postgres-tables"* ]]
    [[ "${output}" == *"helmfile-shacl.yaml sync"* ]]
    [[ "${output}" != *"helmfile-shacl.yaml apply"* ]]
}

@test "validation-deploy decides with deploy_validation.sh, and validation-undeploy deletes the fingerprint" {
    run rule_of validation-deploy
    [[ "${output}" == *"./deploy_validation.sh"* ]]
    run rule_of validation-undeploy
    [[ "${output}" == *"delete configmap shacl-validation-fingerprint"* ]]
}

@test "flink-deploy and flink-undeploy run the KMS deployer Job (gh-1328)" {
    run rule_of flink-deploy
    [[ "${output}" == *"./kms_deployer_run.sh validation deploy"* ]]
    [[ "${output}" != *"deploy_validation.sh"* ]]
    run rule_of flink-undeploy
    [[ "${output}" == *"./kms_deployer_run.sh validation undeploy"* ]]
    [[ "${output}" != *"helmfile"* ]]
}

@test "flink-deploy hands the e2e files and the build settings to the Job" {
    cd "${SRC}"
    run "$(PATH=/usr/local/bin:/usr/bin:/bin command -v make)" -n flink-deploy SHACL=/e/shacl.ttl KNOWLEDGE=/e/knowledge.ttl MODEL=/e/model-instance.jsonld SHARED_JOINS=true
    echo "${output}"
    [[ "${output}" == *"SHACL_FILE=/e/shacl.ttl"* ]]
    [[ "${output}" == *"KNOWLEDGE_FILE=/e/knowledge.ttl"* ]]
    [[ "${output}" == *"MODEL_FILE=/e/model-instance.jsonld"* ]]
    [[ "${output}" == *"SHARED_JOINS=true"* ]]
    run "$(PATH=/usr/local/bin:/usr/bin:/bin command -v make)" -n flink-deploy KMS=../kms/example
    [[ "${output}" != *"SHACL_FILE="* ]]
    # quoted: a package path may hold a space (#1355)
    [[ "${output}" == *"validation deploy '../kms/example'"* ]]
}

# ---------------------------------------------------------------- the KMS deployer (openspec gh-1328-kms-deployer)

package_env() {
    export KMS_DEPLOYER_PACKAGE_NAME=example KMS_DEPLOYER_PACKAGE_VERSION=1.2.0 \
        KMS_DEPLOYER_PACKAGE_DIGEST=sha256:abc KMS_DEPLOYER_VALIDATION_RESULT="${WORK}/result.json"
}

@test "after a completed deploy the fingerprint names the package" {
    package_env
    deploy
    [ "$status" -eq 0 ]
    grep -qx '  package.name: example' "${STATE}/fp.yaml"
    grep -qx '  package.version: 1.2.0' "${STATE}/fp.yaml"
    grep -qx '  package.digest: sha256:abc' "${STATE}/fp.yaml"
    [ "$(jq -r .decision "${WORK}/result.json")" = replace ]
    [ "$(jq -r .job "${WORK}/result.json")" = ss-new ]
    [ "$(jq -r .fingerprint "${WORK}/result.json")" = "$(cat "${STATE}/fp")" ]
}

@test "after a failed deploy neither the fingerprint nor the new package is kept" {
    package_env
    keep_current
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    export STUB_RESYNC_FAIL=1
    deploy
    [ "$status" -ne 0 ]
    [ ! -e "${STATE}/fp.yaml" ]
}

@test "unchanged: the kept fingerprint names the package deployed again" {
    keep_current
    package_env
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"unchanged:"* ]]
    grep -qx '  package.digest: sha256:abc' "${STATE}/fp.yaml"
    [ "$(cat "${STATE}/fp_job")" = ss-0 ]
    [ "$(jq -r .decision "${WORK}/result.json")" = unchanged ]
    [ "$(jq -r .job "${WORK}/result.json")" = ss-0 ]
}

@test "a dry run over the same package says unchanged and changes nothing" {
    keep_current
    package_env
    export DRY_RUN=true
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"dry run: unchanged"* ]]
    [ "$(jq -r .decision "${WORK}/result.json")" = unchanged ]
    [ "$(calls "helmfile -f helmfile-shacl.yaml apply")" -eq 0 ]
    [ "$(calls "make ")" -eq 0 ]
    [ "$(calls "apply -f -")" -eq 0 ]
}

@test "a dry run over another package says replace and changes nothing" {
    keep_current
    package_env
    echo "INSERT shacl-constraints 2" > "${WORK}/sf/output/shacl-constraints.postgres"
    export DRY_RUN=true
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"dry run: replace"* ]]
    [ "$(jq -r .decision "${WORK}/result.json")" = replace ]
    [ "$(calls "delete configmap")" -eq 0 ]
    [ "$(calls "resync")" -eq 0 ]
    [ -e "${STATE}/fp" ]
}

@test "a failed install brings Strimzi's entity operator back from shacl2flink, not from helm/" {
    run rule_of deploy-install-chart
    echo "${output}"
    # every fallback names shacl2flink's Makefile; the helmfile line runs in helm/
    [ "$(grep -c 'enable-strimzi; exit 1' <<<"${output}")" -eq 2 ]
    # shellcheck disable=SC2016  # the Makefile's text
    [ "$(grep -cF '$(MAKE) -C $(CURDIR) enable-strimzi; exit 1' <<<"${output}")" -eq 2 ]
    # iff.rdf is the kafka chart's KafkaTopic, nothing of the package's to delete (#1331)
    [[ "${output}" != *"rdf-kafka.yaml"* ]]
}

# ------------------------------------------------- the dry-run cache (gh-1328)

# known_setup: the package deployed with the build key sha256:b1, its job
# ss-0 running with all its tasks; then a dry run asks KNOWN_ONLY, without a
# build (no table file is there).
known_setup() {
    package_env
    export KMS_DEPLOYER_BUILD_KEY=sha256:b1
    keep_current
    rm -f "${WORK}/sf/output/"*.postgres "${WORK}/result.json"
    export DRY_RUN=true KNOWN_ONLY=true
}

@test "a deploy keeps the build key beside the fingerprint, and its result says it was built" {
    package_env
    export KMS_DEPLOYER_BUILD_KEY=sha256:b1
    deploy
    [ "$status" -eq 0 ]
    grep -qx '  build: sha256:b1' "${STATE}/fp.yaml"
    [ "$(jq -r .cached "${WORK}/result.json")" = false ]
}

@test "known: a dry run of the deployed package and build answers unchanged without a build" {
    known_setup
    deploy
    [ "$status" -eq 0 ]
    [[ "${output}" == *"dry run: unchanged, from the cache"* ]]
    [ "$(jq -r .decision "${WORK}/result.json")" = unchanged ]
    [ "$(jq -r .job "${WORK}/result.json")" = ss-0 ]
    [ "$(jq -r .cached "${WORK}/result.json")" = true ]
    [ "$(jq -r .fingerprint "${WORK}/result.json")" = "$(cat "${STATE}/fp")" ]
    [ "$(calls "helmfile")" -eq 0 ]
    [ "$(calls "apply -f -")" -eq 0 ]
}

@test "known: another package is not known, and nothing is rendered or changed" {
    known_setup
    export KMS_DEPLOYER_PACKAGE_DIGEST=sha256:other
    deploy
    [ "$status" -eq 3 ]
    [[ "${output}" == *"not known: the package differs"* ]]
    [ ! -e "${WORK}/result.json" ]
    [ "$(calls "helmfile")" -eq 0 ]
}

@test "known: another build key is not known" {
    known_setup
    export KMS_DEPLOYER_BUILD_KEY=sha256:b2
    deploy
    [ "$status" -eq 3 ]
    [[ "${output}" == *"not known: built from other inputs"* ]]
}

@test "known: the kept job not running with all its tasks is not known" {
    known_setup
    export STUB_TASKS_DOWN=1
    deploy
    [ "$status" -eq 3 ]
    [[ "${output}" == *"not known: "*"all its tasks"* ]]
}

@test "known: without a build key or a package nothing is known" {
    known_setup
    unset KMS_DEPLOYER_BUILD_KEY
    deploy
    [ "$status" -eq 3 ]
    known_setup
    unset KMS_DEPLOYER_PACKAGE_DIGEST
    deploy
    [ "$status" -eq 3 ]
}

@test "known: only for a dry run" {
    known_setup
    export DRY_RUN=false
    deploy
    [ "$status" -eq 2 ]
    [ "$(calls "helmfile")" -eq 0 ]
}


# ------------------------------------------- the fingerprint alone (gh-1328)

@test "FINGERPRINT_ONLY: the deploy's fingerprint, printed alone, without the cluster" {
    deploy
    expected=$(fingerprint_of_run "${output}")
    : > "${CALLS}"
    export FINGERPRINT_ONLY=true
    deploy
    [ "$status" -eq 0 ]
    [ "${output}" = "${expected}" ]
    [ "$(calls "kubectl")" -eq 0 ]
}
