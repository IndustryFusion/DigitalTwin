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
# The model target of the KMS deployer Job on a platform (openspec
# gh-1328-kms-deployer, kms-deployer/model-deployment): the dry-run counts,
# the deploy, the record of created entities, and the safeguard: an entity
# the deployer did not create is updated but never deleted. The tests build on
# each other in file order; the last one undeploys.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

NAMESPACE=${NAMESPACE:-iff}
SHACL2FLINK=$(cd "${BATS_TEST_DIRNAME}/../../.." && pwd)
E2E_KMS=${E2E_KMS:-${SHACL2FLINK}/tests/e2e-kms}
# A model of its own, written by setup_file: three entities, so that one can
# be foreign and the others created.
MODEL="${BATS_FILE_TMPDIR:-/tmp}/kms-deployer-model.jsonld"
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth/realms}
NGSILD_URL=${NGSILD_URL:-http://ngsild.local}
RECORD=kms-model-deployment

kube() {
    kubectl -n "${NAMESPACE}" "$@"
}

model_ids() {
    jq -r 'if type == "array" then .[] else (."@graph" // [.])[] end | .id // ."@id"' "${MODEL}" | sort -u
}

token() {
    local password
    password=$(kube get secret credential-iff-realm-user-iff -o jsonpath='{.data.password}' | base64 -d)
    curl -s -d client_id=scorpio -d username=realm_user -d "password=${password}" -d grant_type=password \
        "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq -r .access_token
}

entity_status() {  # entity_status <id>: the broker's HTTP status for it
    curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(token)" \
        "${NGSILD_URL}/ngsi-ld/v1/entities/$1"
}

owned() {  # the ids the record says the deployer created
    kube get configmap "${RECORD}" -o jsonpath='{.binaryData.owned}' | base64 -d | gunzip
}

run_model() {  # run_model <log> <action>
    local log=$1 rc=0
    SHACL_FILE="${E2E_KMS}/shacl.ttl" KNOWLEDGE_FILE="${E2E_KMS}/knowledge.ttl" MODEL_FILE="${MODEL}" \
        NAMESPACE="${NAMESPACE}" "${SHACL2FLINK}/kms_deployer_run.sh" model "$2" > "${log}" 2>&1 || rc=$?
    # as comments: the Job's own bats lines would break this suite's TAP stream
    tail -20 "${log}" | sed 's/^/# /' >&3
    grep '^kms-deployer result: ' "${log}" | tail -1 | sed 's/^kms-deployer result: //' > "${BATS_FILE_TMPDIR}/result.json"
    return "${rc}"
}

setup_file() {
    export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-1800}
    jq -n '[range(1; 4) | {
        "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
        id: "urn:kms-deployer-test:\(.)",
        type: "https://industry-fusion.com/types/v0.9/kmsDeployerTest",
        "https://industry-fusion.com/types/v0.9/state": {type: "Property", value: "ON"}}]' > "${MODEL}"
    # one entity of the model, created by someone else before the deploy
    FOREIGN=$(model_ids | head -1)
    export FOREIGN
    jq --arg id "${FOREIGN}" '[(if type == "array" then .[] else (."@graph" // [.])[] end) | select((.id // ."@id") == $id)]' \
        "${MODEL}" > "${BATS_FILE_TMPDIR}/foreign.json"
    curl -s -o /dev/null -X POST -H "Authorization: Bearer $(token)" -H "Content-Type: application/ld+json" \
        --data-binary "@${BATS_FILE_TMPDIR}/foreign.json" "${NGSILD_URL}/ngsi-ld/v1/entityOperations/upsert"
}

@test "a dry run counts every entity of the main model and changes nothing" {
    kube delete configmap "${RECORD}" --ignore-not-found
    DRY_RUN=true run_model "${BATS_FILE_TMPDIR}/dry.log" deploy
    n=$(model_ids | wc -l)
    jq -e --argjson n "${n}" '.outcome == "succeeded" and .dryRun
        and (.model.create + .model.update + .model.updateForeign) == $n
        and .model.updateForeign >= 1 and .model.delete == 0' "${BATS_FILE_TMPDIR}/result.json"
    grep -q "updateForeign ${FOREIGN}" "${BATS_FILE_TMPDIR}/dry.log"
    [ -z "$(kube get configmap "${RECORD}" --ignore-not-found -o name)" ]
}

@test "the deploy: every entity of the model is in the broker, the record holds the created ones" {
    run_model "${BATS_FILE_TMPDIR}/deploy.log" deploy
    jq -e '.outcome == "succeeded" and .model.create >= 1' "${BATS_FILE_TMPDIR}/result.json"
    while read -r id; do
        [ "$(entity_status "${id}")" = 200 ] || { echo "missing: ${id}"; false; }
    done < <(model_ids)
    [ "$(kube get configmap "${RECORD}" -o jsonpath='{.data.package\.name}')" = adhoc ]
    run ! grep -qx "${FOREIGN}" < <(owned)
    [ "$(owned | wc -l)" -ge 1 ]
}

@test "the same package again: nothing to create, the created ones are updates" {
    DRY_RUN=true run_model "${BATS_FILE_TMPDIR}/again.log" deploy
    jq -e '.model.create == 0 and .model.delete == 0 and .model.update >= 1' "${BATS_FILE_TMPDIR}/result.json"
}

@test "the undeploy deletes what the deployer created and keeps the entity it did not create" {
    owned > "${BATS_FILE_TMPDIR}/owned"
    run_model "${BATS_FILE_TMPDIR}/undeploy.log" undeploy
    jq -e '.outcome == "succeeded" and .model.delete >= 1' "${BATS_FILE_TMPDIR}/result.json"
    while read -r id; do
        [ "$(entity_status "${id}")" = 404 ] || { echo "left: ${id}"; false; }
    done < "${BATS_FILE_TMPDIR}/owned"
    [ "$(entity_status "${FOREIGN}")" = 200 ]
    [ -z "$(kube get configmap "${RECORD}" --ignore-not-found -o name)" ]
}

teardown_file() {
    curl -s -o /dev/null -X DELETE -H "Authorization: Bearer $(token)" "${NGSILD_URL}/ngsi-ld/v1/entities/${FOREIGN}" || true
}
