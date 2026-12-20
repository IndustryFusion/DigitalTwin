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
# gh-1328-kms-deployer, kms-deployer/model-import): the dry-run counts, the
# import as an idempotent upsert of the most recent instance per attribute,
# an entity a device wrote keeping its other attributes, no deployment
# state, and a model whose context can't be loaded refused before anything is
# written (gh-1568-kms-context-check). The tests build on each other in file
# order.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

NAMESPACE=${NAMESPACE:-iff}
SHACL2FLINK=$(cd "${BATS_TEST_DIRNAME}/../../.." && pwd)
E2E_KMS=${E2E_KMS:-${SHACL2FLINK}/tests/e2e-kms}
# A model of its own, written by setup_file: three entities; the first is
# also written by "a device" before the import, the last has its state at
# three times.
MODEL="${BATS_FILE_TMPDIR:-/tmp}/kms-deployer-model.jsonld"
# A model of one entity whose context answers 404: the broker could not load it.
UNLOADABLE_MODEL="${BATS_FILE_TMPDIR:-/tmp}/kms-deployer-unloadable.jsonld"
UNLOADABLE_ID=urn:kms-deployer-test:unloadable
UNLOADABLE_CONTEXT=${UNLOADABLE_CONTEXT:-https://industryfusion.github.io/contexts/kms-deployer-test/no-such-context.jsonld}
# A valid context served by a Service in the platform's namespace: the deployer
# reaches it, the broker's egress policy does not (helm/charts/scorpio README "Egress").
INCLUSTER=kms-deployer-test-context
INCLUSTER_CONTEXT=http://${INCLUSTER}.${NAMESPACE}.svc.cluster.local:8000/context.jsonld
SERVER_IMAGE=${SERVER_IMAGE:-python:3.12-alpine}
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth/realms}
NGSILD_URL=${NGSILD_URL:-http://ngsild.local}
TYPES=https://industry-fusion.com/types/v0.9

kube() {
    kubectl -n "${NAMESPACE}" "$@"
}

model_ids() {
    jq -r '.[] | .id' "${MODEL}" | sort -u
}

token() {
    local password
    password=$(kube get secret credential-iff-realm-user-iff -o jsonpath='{.data.password}' | base64 -d)
    curl -s -d client_id=scorpio -d username=realm_user -d "password=${password}" -d grant_type=password \
        "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq -r .access_token
}

entity() {  # entity <id>: the broker's entity as key-values, or nothing
    curl -s -f -H "Authorization: Bearer $(token)" -H 'Accept: application/json' \
        "${NGSILD_URL}/ngsi-ld/v1/entities/$1?options=keyValues" || true
}

delete_model_entities() {
    local id
    for id in $(model_ids); do
        curl -s -o /dev/null -X DELETE -H "Authorization: Bearer $(token)" "${NGSILD_URL}/ngsi-ld/v1/entities/${id}" || true
    done
}

run_model() {  # run_model <log> [model file]
    local log=$1 model=${2:-${MODEL}} rc=0
    SHACL_FILE="${E2E_KMS}/shacl.ttl" KNOWLEDGE_FILE="${E2E_KMS}/knowledge.ttl" MODEL_FILE="${model}" \
        NAMESPACE="${NAMESPACE}" REQUESTED_BY=bats "${SHACL2FLINK}/kms_deployer_run.sh" model import > "${log}" 2>&1 || rc=$?
    # as comments: the Job's own bats lines would break this suite's TAP stream
    tail -20 "${log}" | sed 's/^/# /' >&3
    grep '^kms-deployer result: ' "${log}" | tail -1 | sed 's/^kms-deployer result: //' > "${BATS_FILE_TMPDIR}/result.json"
    return "${rc}"
}

setup_file() {
    export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-1800}
    jq -n --arg t "${TYPES}" '[range(1; 4) | {
        "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
        id: "urn:kms-deployer-test:\(.)",
        type: "\($t)/kmsDeployerTest",
        "\($t)/state": {type: "Property", value: "ON"}}]
      | .[2]["\($t)/state"] = [
        {type: "Property", value: "AT10", observedAt: "2026-01-01T10:00:00.000Z"},
        {type: "Property", value: "AT12", observedAt: "2026-01-01T12:00:00.000Z"},
        {type: "Property", value: "AT11", observedAt: "2026-01-01T11:00:00.000Z"}]' > "${MODEL}"
    DEVICE=$(model_ids | head -1)
    export DEVICE
    delete_model_entities
    # the device's entity: the same id, an attribute of its own
    jq -n --arg id "${DEVICE}" --arg t "${TYPES}" '[{
        "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
        id: $id, type: "\($t)/kmsDeployerTest",
        "\($t)/temperature": {type: "Property", value: 21}}]' > "${BATS_FILE_TMPDIR}/device.json"
    curl -s -o /dev/null -X POST -H "Authorization: Bearer $(token)" -H "Content-Type: application/ld+json" \
        --data-binary "@${BATS_FILE_TMPDIR}/device.json" "${NGSILD_URL}/ngsi-ld/v1/entityOperations/upsert"
}

@test "a dry run counts every entity of the main model and changes nothing" {
    DRY_RUN=true run_model "${BATS_FILE_TMPDIR}/dry.log"
    jq -e '.outcome == "succeeded" and .action == "import" and .dryRun and .requestedBy == "bats"
        and .model == {entities: 3, create: 2, update: 1}' "${BATS_FILE_TMPDIR}/result.json"
    grep -q "update ${DEVICE}" "${BATS_FILE_TMPDIR}/dry.log"
    [ -z "$(entity urn:kms-deployer-test:2)" ]
}

@test "the import: every entity in the broker, the latest instance, the device's attribute kept" {
    run_model "${BATS_FILE_TMPDIR}/import.log"
    jq -e '.outcome == "succeeded" and .model == {entities: 3, create: 2, update: 1}' "${BATS_FILE_TMPDIR}/result.json"
    while read -r id; do
        [ -n "$(entity "${id}")" ] || { echo "missing: ${id}"; false; }
    done < <(model_ids)
    entity urn:kms-deployer-test:3 | jq -e --arg t "${TYPES}" '.["\($t)/state"] == "AT12"'
    entity "${DEVICE}" | jq -e --arg t "${TYPES}" '.["\($t)/temperature"] == 21 and .["\($t)/state"] == "ON"'
}

@test "imported twice: nothing to create, the broker as after one import, no deployment state" {
    entity urn:kms-deployer-test:2 > "${BATS_FILE_TMPDIR}/before.json"
    run_model "${BATS_FILE_TMPDIR}/again.log"
    jq -e '.outcome == "succeeded" and .model == {entities: 3, create: 0, update: 3}' "${BATS_FILE_TMPDIR}/result.json"
    entity urn:kms-deployer-test:2 | diff - "${BATS_FILE_TMPDIR}/before.json"
    [ -z "$(kube get configmap kms-model-deployment --ignore-not-found -o name)" ]
}

@test "a model whose context can't be loaded: dry run and import are refused, nothing is written" {
    jq -n --arg id "${UNLOADABLE_ID}" --arg c "${UNLOADABLE_CONTEXT}" --arg t "${TYPES}" '[{
        "@context": $c, id: $id, type: "\($t)/kmsDeployerTest",
        "\($t)/state": {type: "Property", value: "ON"}}]' > "${UNLOADABLE_MODEL}"
    for dry in true false; do
        DRY_RUN=${dry} run -3 run_model "${BATS_FILE_TMPDIR}/unloadable-${dry}.log" "${UNLOADABLE_MODEL}"
        jq -e --arg c "${UNLOADABLE_CONTEXT}" '.outcome == "rejected" and .step == "import"
            and (.message | contains($c)) and (.message | contains("cannot be loaded")) and (.message | contains("HTTP 404"))
            and (.message | contains("nothing has been written"))' "${BATS_FILE_TMPDIR}/result.json"
        [ -z "$(entity "${UNLOADABLE_ID}")" ]
    done
}

@test "a context inside the cluster is out of the broker's reach: refused, though the deployer loads it" {
    kube run "${INCLUSTER}" --image="${SERVER_IMAGE}" --restart=Never --port=8000 --command -- sh -c \
        'mkdir -p /srv && echo "{\"@context\": {\"ex\": \"https://example.org/\"}}" > /srv/context.jsonld && cd /srv && exec python3 -m http.server 8000' >/dev/null
    kube expose pod "${INCLUSTER}" --port=8000 >/dev/null
    kube wait --for=condition=Ready "pod/${INCLUSTER}" --timeout=180s >/dev/null
    jq -n --arg id "${UNLOADABLE_ID}" --arg c "${INCLUSTER_CONTEXT}" --arg t "${TYPES}" '[{
        "@context": $c, id: $id, type: "\($t)/kmsDeployerTest",
        "\($t)/state": {type: "Property", value: "ON"}}]' > "${UNLOADABLE_MODEL}"
    run -3 run_model "${BATS_FILE_TMPDIR}/incluster.log" "${UNLOADABLE_MODEL}"
    jq -e --arg c "${INCLUSTER_CONTEXT}" '.outcome == "rejected" and .step == "import" and (.message | contains($c))
        and (.message | contains("though the deployer can"))' "${BATS_FILE_TMPDIR}/result.json"
    [ -z "$(entity "${UNLOADABLE_ID}")" ]
}

@test "the model takes no deploy or undeploy" {
    run -2 env NAMESPACE="${NAMESPACE}" "${SHACL2FLINK}/kms_deployer_run.sh" model undeploy
}

teardown_file() {
    delete_model_entities
    curl -s -o /dev/null -X DELETE -H "Authorization: Bearer $(token)" "${NGSILD_URL}/ngsi-ld/v1/entities/${UNLOADABLE_ID}" || true
    kube delete pod,service "${INCLUSTER}" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
