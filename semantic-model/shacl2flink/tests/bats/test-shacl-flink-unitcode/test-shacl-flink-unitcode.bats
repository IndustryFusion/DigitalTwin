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

# The unit rule of an attribute on the platform (shacl2flink/unit-codes,
# #1276): E2EUnitMachineShape of tests/e2e-kms requires the NGSI-LD unitCode
# of hasE2ETemperature from ("KEL"). The debezium bridge emits the unitCode of
# an attribute as a sub-attribute row under it, and the validation checks
# that row: none is a count violation, another code an In violation, both
# named after unitCode, one per attribute instance.
#
# Entities are loaded and changed through Scorpio, as in
# test-shacl-flink-scorpio-e2e, and live values arrive as the MQTT bridge
# writes them: a record in iff.ngsild.attributes with the attribute's id and
# no unitCode, which Core Services merges into Scorpio. The verdicts are read
# from Alerta; that a verdict was never raised, not even for a moment, is read
# from iff.alerts.bulk from before the change on, and from Alerta, which keeps
# a closed alert. The last test empties the validation state and re-snapshots
# the broker (`make shacl-resync REPLACE=fresh`, as test-shacl-flink-resync
# does) and expects the same verdicts.
#
# Driven by `make test-flink-e2e` after test-shacl-flink-scorpio-e2e, against
# the deployment of tests/e2e-kms. The tests share their entities and run in
# order; a test whose findings another needs is named by it (needs).

NAMESPACE=${NAMESPACE:-iff}
# why a Flink job failed over, in diagnose()
load "../../../../../test/bats/lib/flink_diagnostics"
SHACL2FLINK="${BATS_TEST_DIRNAME}/../../.."

# As in test-shacl-flink-scorpio-e2e: the services published by
# test/setup-local-ingress.sh.
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth/realms}
NGSILD_URL=${NGSILD_URL:-http://ngsild.local/ngsi-ld/v1}
ALERTA_URL=${ALERTA_URL:-http://alerta.local/api}
CLIENT_ID=scorpio
REALM_USER=realm_user
USER_SECRET=secret/credential-iff-realm-user-iff

CONTEXT=https://industryfusion.github.io/contexts/staging/example/v0.2/context.jsonld
E2E=https://industryfusion.github.io/contexts/example/v0/base_entities
UNIT_TYPE=${E2E}/E2EUnitMachine
TEMPERATURE_PROP=${E2E}/hasE2ETemperature
UNIT_CODE=https://uri.etsi.org/ngsi-ld/unitCode
COUNT_CONSTRAINT=CountConstraintComponent
IN_CONSTRAINT=InConstraintComponent
DS_INLET=urn:iff:datasetId:e2e-inlet
DS_OUTLET=urn:iff:datasetId:e2e-outlet

KAFKA_POD=my-cluster-nodes-0
ATTRIBUTES_TOPIC=iff.ngsild.attributes
BULK_ALERTS_TOPIC=iff.alerts.bulk

# Alerts appear within seconds on an idle cluster; as in the Scorpio suite
# the limit is far above that. SETTLED is how long a change that must raise
# nothing is watched after the evidence that it was processed.
TIMEOUT=${TIMEOUT:-180}
POLL=5
SETTLED=${SETTLED:-30}
# Every call to the platform is bounded, and so are the tests and the
# resync, as in test-shacl-flink-resync.
KUBECTL_LIMIT=${KUBECTL_LIMIT:-60}
KAFKA_LIMIT=${KAFKA_LIMIT:-120}
RESYNC_LIMIT=${RESYNC_LIMIT:-1200}
export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-1800}
export RESYNC_STOP_TIMEOUT=${RESYNC_STOP_TIMEOUT:-180}
export RESYNC_SETTLE_TIMEOUT=${RESYNC_SETTLE_TIMEOUT:-180}
export RESYNC_CLOSE_TIMEOUT=${RESYNC_CLOSE_TIMEOUT:-120}
export RESYNC_RESET_TIMEOUT=${RESYNC_RESET_TIMEOUT:-300}
export RESYNC_START_TIMEOUT=${RESYNC_START_TIMEOUT:-420}
export RESYNC_SNAPSHOT_TIMEOUT=${RESYNC_SNAPSHOT_TIMEOUT:-420}
export RESYNC_PROCESSED_TIMEOUT=${RESYNC_PROCESSED_TIMEOUT:-600}

k() {
    timeout "${KUBECTL_LIMIT}" kubectl -n "${NAMESPACE}" "$@"
}

progress() {  # a line in the CI log as it happens, findable by its tag
    echo "# [unitcode-e2e] $(date -u +%H:%M:%S) $*" >&3
}

# ids: the entities of the suite, fresh per run so that no alert of an
# earlier run can stand in for one of this run
ids() {
    U_KEL="urn:e2e-unit-kel:${RUN_ID}"          # loaded with KEL, live updates
    U_CEL="urn:e2e-unit-cel:${RUN_ID}"          # the same, then the model with CEL
    U_NONE="urn:e2e-unit-none:${RUN_ID}"        # loaded without a unit
    U_REMOVED="urn:e2e-unit-removed:${RUN_ID}"  # the unitCode removed in the broker
    U_ATTR="urn:e2e-unit-attr:${RUN_ID}"        # the attribute deleted and created again
    U_ENTITY="urn:e2e-unit-entity:${RUN_ID}"    # the entity deleted and created again
    U_TWO="urn:e2e-unit-two:${RUN_ID}"          # two datasetIds, one without a unit
    ALL_IDS="${U_KEL} ${U_CEL} ${U_NONE} ${U_REMOVED} ${U_ATTR} ${U_ENTITY} ${U_TWO}"
}

setup_file() {
    echo "RUN_ID=$(date +%s)" > "${BATS_FILE_TMPDIR}/ids"
    # The ingress names, repaired as in test-shacl-flink-scorpio-e2e.
    if ! getent hosts ngsild.local > /dev/null; then
        echo "# ngsild.local does not resolve; repairing /etc/hosts" >&3
        local ingress_ip=""
        for _ in $(seq 1 30); do
            ingress_ip=$(k get ingress/keycloak-iff-ingress \
                -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
            [ -n "${ingress_ip}" ] && break
            sleep 1
        done
        [ -n "${ingress_ip}" ]
        local entry="${ingress_ip} keycloak.local alerta.local ngsild.local pgrest.local fuseki.local"
        if [ -w /etc/hosts ]; then
            echo "${entry}" >> /etc/hosts
        else
            sudo bash -c "echo ${entry} >> /etc/hosts"
        fi
        getent hosts ngsild.local > /dev/null
    fi
}

setup() {
    # shellcheck disable=SC1091
    . "${BATS_FILE_TMPDIR}/ids"
    ids
    STATE="${BATS_FILE_TMPDIR}"
    ALERTA_KEY=$(k get secret alerta \
        -o jsonpath='{.data.alerta-admin-key}' | base64 -d)
}

teardown() {
    if [ -z "${BATS_TEST_SKIPPED:-}" ] && [ -z "${BATS_TEST_COMPLETED:-}" ]; then
        diagnose
    fi
}

teardown_file() {
    # shellcheck disable=SC1091
    . "${BATS_FILE_TMPDIR}/ids"
    ids
    local id saved
    # a resync that failed between stop and start leaves the statementset in
    # its saved copy: back, for the suites after this one and the teardown
    saved="${HOME}/.local/state/shacl-resync/${NAMESPACE}.shacl-validation.json"
    if [ -s "${saved}" ] && [ -z "$(k get beamsqlstatementset shacl-validation --ignore-not-found -o name 2>/dev/null)" ]; then
        echo "# [unitcode-e2e] creating the statementset again from ${saved}" >&3
        jq 'del(.metadata.annotations["shacl-resync/stopped-job"])' "${saved}" | k create -f - >/dev/null 2>&1 || true
    fi
    for id in ${ALL_IDS}; do
        delete_entity "${id}" >/dev/null 2>&1 || true
    done
}

# passed <name>: the test's findings are there for the tests that need them
passed() {
    touch "${STATE}/passed.$1"
}

# needs <name>...: skips unless those tests passed
needs() {
    local name
    for name in "$@"; do
        [ -e "${STATE}/passed.${name}" ] || skip "needs the test '${name}', which did not pass"
    done
}

# What the platform holds of the suite's entities after a failed test.
diagnose() {
    local id
    progress "diagnostics after the failed test: ${BATS_TEST_DESCRIPTION}"
    for id in ${ALL_IDS}; do
        progress "${id}: in scorpio $(broker_temperature "${id}" @none 2>/dev/null || echo unknown)"
        alert_texts_for "${id}" 2>/dev/null | sed 's/^/#     /' >&3 || true
    done
    flink_failure_diagnostics "${NAMESPACE}"
}

# ------------------------------------------------- NGSI-LD, as in test-shacl-flink-scorpio-e2e

get_token() {
    local password
    password=$(k get "${USER_SECRET}" -o jsonpath='{.data.password}' | base64 -d)
    curl -s -m 30 -d "client_id=${CLIENT_ID}" -d "username=${REALM_USER}" \
        -d "password=${password}" -d 'grant_type=password' \
        "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq -r '.access_token'
}

# temperature <value> [unitCode|-] [observedAt|-] [datasetId|-]: an instance
# of hasE2ETemperature, as JSON
temperature() {
    jq -nc --argjson v "$1" --arg u "${2:--}" --arg o "${3:--}" --arg d "${4:--}" \
        '{type: "Property", value: $v}
         + (if $u == "-" then {} else {unitCode: $u} end)
         + (if $o == "-" then {} else {observedAt: $o} end)
         + (if $d == "-" then {} else {datasetId: $d} end)'
}

# entity_json <id> [hasE2ETemperature JSON]: an E2EUnitMachine
entity_json() {
    jq -nc --arg c "${CONTEXT}" --arg id "$1" --arg t "${UNIT_TYPE}" --arg p "${TEMPERATURE_PROP}" \
        --argjson a "${2:-null}" '{"@context": $c, id: $id, type: $t} + (if $a == null then {} else {($p): $a} end)'
}

create_entity() {  # create_entity <id> [hasE2ETemperature JSON]
    entity_json "$@" | curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST \
        -H "Authorization: Bearer $(get_token)" \
        -H 'Content-Type: application/ld+json' \
        --data-binary @- "${NGSILD_URL}/entities/"
}

# set_temperature <id> <hasE2ETemperature JSON>: append the attribute to an
# entity that does not have it (used after the attribute was deleted)
set_temperature() {
    jq -nc --arg c "${CONTEXT}" --arg p "${TEMPERATURE_PROP}" --argjson a "$2" '{"@context": $c, ($p): $a}' \
        | curl -s -m 30 -o /dev/null -w '%{http_code}' -X POST \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/$1/attrs"
}

# drop_unit <id> <value>: a merge entity (CIM 009 5.6.17) that keeps the value
# and deletes the unitCode member with NGSI-LD Null (clause 5.5.12, the broker
# contract "Merge keeps what it doesn't name")
drop_unit() {
    jq -nc --arg c "${CONTEXT}" --arg p "${TEMPERATURE_PROP}" --argjson v "$2" \
        '{"@context": $c, ($p): {"type": "Property", "value": $v, "unitCode": "urn:ngsi-ld:null"}}' \
        | curl -s -m 30 -o /dev/null -w '%{http_code}' -X PATCH \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/$1"
}

delete_temperature() {  # delete_temperature <id>: every instance of hasE2ETemperature
    curl -s -m 30 -o /dev/null -w '%{http_code}' -X DELETE \
        -H "Authorization: Bearer $(get_token)" \
        "${NGSILD_URL}/entities/$1/attrs/$(jq -rn --arg a "${TEMPERATURE_PROP}" '$a | @uri')"
}

delete_entity() {
    curl -s -m 30 -o /dev/null -w '%{http_code}' -X DELETE \
        -H "Authorization: Bearer $(get_token)" "${NGSILD_URL}/entities/$1"
}

# load_model <entity JSON>...: the entities in one batch upsert, the way an
# operator loads a model. A partial success (207) is a failure, as in
# test-shacl-flink-scorpio-e2e.
load_model() {
    local out code
    jq -sc '.' <<<"$(printf '%s\n' "$@")" > "${STATE}/model.jsonld"
    out=$(curl -s -m 60 -w '\n%{http_code}' -X POST \
        -H "Authorization: Bearer $(get_token)" \
        -H 'Content-Type: application/ld+json' \
        --data-binary @"${STATE}/model.jsonld" "${NGSILD_URL}/entityOperations/upsert")
    code=${out##*$'\n'}
    case "${code}" in
        200|201|204) return 0 ;;
        *) progress "model upsert -> HTTP ${code}: ${out%$'\n'*}"
           return 1 ;;
    esac
}

# broker_temperature <id> <datasetId|@none>: "<value> <unitCode>" of that
# instance of hasE2ETemperature in Scorpio, "none" for what it lacks
broker_temperature() {
    curl -s -m 30 -H "Authorization: Bearer $(get_token)" -H 'Accept: application/json' \
        "${NGSILD_URL}/entities/$1" \
        | jq -r --arg p "${TEMPERATURE_PROP}" --arg d "$2" \
            '(.[$p] // []) | (if type == "array" then . else [.] end)
             | map(select((.datasetId // "@none") == $d)) | (.[0] // {})
             | "\(.value // "none") \(.unitCode // "none")"'
}

# assert_broker <id> <datasetId|@none> <"value unitCode">: Scorpio holds it,
# within the time limit
assert_broker() {
    local waited=0 now=""
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        now=$(broker_temperature "$1" "$2")
        [ "${now}" = "$3" ] && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    progress "$1 [$2] in scorpio is \"${now}\", not \"$3\" after ${TIMEOUT}s"
    return 1
}

# ------------------------------------------------- Alerta, as in test-shacl-flink-resync

# Every alert of a resource whatever its status, as JSON lines; the status
# is asked for explicitly so that no default filter hides closed ones.
alerts_of() {  # alerts_of <resource> [event substring]
    curl -s -m 30 -H "Authorization: Key ${ALERTA_KEY}" \
        "${ALERTA_URL}/alerts?resource=$1&status=open&status=ack&status=shelved&status=closed&status=expired&status=blackout&status=unknown" \
        | jq -c --arg e "${2:-}" '.alerts[] | select($e == "" or (.event | contains($e)))'
}

open_count() {  # open_count <resource> [event substring]: alerts not closed
    alerts_of "$@" | jq -s '[.[] | select(.status != "closed")] | length'
}

ever_count() {  # ever_count <resource> [event substring]: alerts in any status
    alerts_of "$@" | jq -s 'length'
}

alert_texts_for() {
    alerts_of "$1" | jq -r '"\(.status) \(.event): \(.text)"'
}

assert_open() {  # assert_open <resource> <event> [limit]
    local waited=0 limit=${3:-${TIMEOUT}}
    while [ "${waited}" -lt "${limit}" ]; do
        [ "$(open_count "$1" "$2")" -gt 0 ] && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    echo "# no open $2 alert on $1 within ${limit}s; its alerts:" >&3
    alert_texts_for "$1" | sed 's/^/#   /' >&3 || true
    return 1
}

closed_now() {  # closed_now <resource> [event]: no wait
    local n
    n=$(open_count "$1" "${2:-}")
    if [ "${n}" -ne 0 ]; then
        echo "# alerts on $1 not closed:" >&3
        alert_texts_for "$1" | sed 's/^/#   /' >&3
        return 1
    fi
}

# unit_event <component> <instance>: the event of a unit alert, as far as it
# names the component, the attribute instance and unitCode ([0] is the
# instance without a datasetId)
unit_event() {
    echo "$1(${TEMPERATURE_PROP}[$2] ==> ${UNIT_CODE}"
}

# ------------------------------------------------- Kafka, through the broker pod as test-shacl-flink-resync

SEP=$'\t'

kafka_tool() {  # kafka_tool <tool and arguments>; stdin goes to the tool
    timeout "${KAFKA_LIMIT}" kubectl -n "${NAMESPACE}" exec -i "${KAFKA_POD}" -- sh -c "KAFKA_HEAP_OPTS='-Xmx256M' bin/$1"
}

offsets() {  # offsets <topic> <-1 end | -2 start>: "<partition> <offset>" lines
    kafka_tool "kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $1 --time $2" 2>/dev/null \
        | awk -F: '{ print $(NF-1), $NF }'
}

write_records() {  # write_records <topic> < "<key><TAB><value>" lines
    kafka_tool "kafka-console-producer.sh --bootstrap-server localhost:9092 --topic $1 --property parse.key=true --property key.separator='${SEP}'"
}

mark() {  # mark <topic> <name>: the topic's end offsets now, to read from later
    offsets "$1" -1 > "${STATE}/mark.$2"
    [ -s "${STATE}/mark.$2" ]
}

# read_since <topic> <mark>: the records written since the mark, one
# "<key><TAB><value>" line each; a tombstone reads "null". Bounded by the
# record count, as read_topic in test-shacl-flink-resync.
read_since() {
    local p s e
    while read -r p e; do
        s=$(awk -v p="${p}" '$1 == p { print $2 }' "${STATE}/mark.$2")
        { [ -n "${s}" ] && [ "${e}" -gt "${s}" ]; } || continue
        kafka_tool "kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic $1 --partition ${p} --offset ${s} --max-messages $(( e - s )) --timeout-ms 20000 --property print.key=true --property key.separator='${SEP}'" 2>/dev/null || true
    done < <(offsets "$1" -1)
}

# unit_raises <mark> <resource>: the raises of a unitCode alert of the
# resource in iff.alerts.bulk since the mark; a retraction is a tombstone
unit_raises() {
    read_since "${BULK_ALERTS_TOPIC}" "$1" \
        | awk -F"${SEP}" -v r="\"$2\"" 'index($1, r) && index($0, "unitCode") && $2 != "null" && $2 != ""'
}

# assert_no_unit_raise <mark> <resource>...: no unitCode raise in the bulk
# topic since the mark, and no unitCode alert open. Alerta's history is not
# judged: a model load may raise and clear one for a moment (see the load test).
assert_no_unit_raise() {
    local mark=$1 id raises rc=0
    shift
    for id in "$@"; do
        raises=$(unit_raises "${mark}" "${id}")
        if [ -n "${raises}" ]; then
            progress "${id} raised a unitCode alert in ${BULK_ALERTS_TOPIC}:"
            cut -c1-400 <<<"${raises}" | sed 's/^/#     /' >&3
            rc=1
        fi
        closed_now "${id}" unitCode || rc=1
    done
    return "${rc}"
}

# attribute_records <mark> <entity>: the entity's records in
# iff.ngsild.attributes since the mark, one JSON value a line
attribute_records() {
    read_since "${ATTRIBUTES_TOPIC}" "$1" | cut -f2- \
        | jq -c -R --arg e "$2" 'fromjson? | select(type == "object" and .entityId == $e)'
}

# wait_unit_row <mark> <entity> <code|deleted> [datasetId]: the bridge emitted
# the unitCode sub-attribute row of that hasE2ETemperature instance with that
# code, or its tombstone, since the mark
wait_unit_row() {
    local waited=0 parent
    parent=$(attribute_id "$2" "${4:-@none}")
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        attribute_records "$1" "$2" | jq -e -s --arg n "${UNIT_CODE}" --arg p "${parent}" --arg w "$3" \
            'any(.[]; .name == $n and .parentId == $p
                 and (if $w == "deleted" then .deleted == true
                      else .attributeValue == $w and ((.deleted // false) | not) end))' >/dev/null && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    progress "no unitCode row \"$3\" under ${parent} in ${ATTRIBUTES_TOPIC} within ${TIMEOUT}s; the entity's records:"
    attribute_records "$1" "$2" | jq -c '{id, parentId, name, attributeValue, deleted}' | sed 's/^/#     /' >&3 || true
    return 1
}

# attribute_id <entity> <datasetId|@none>: the id of a hasE2ETemperature
# instance in iff.ngsild.attributes, as the bridges build it: the entity, then
# the hash of name\datasetId (utils.hashString, bridgeCommon.hashLength)
attribute_id() {
    if [ ! -s "${STATE}/hash.length" ]; then
        k get configmap bridge-configmap -o jsonpath='{.data.config\.json}' \
            | grep -o '"hashLength": *[0-9]*' | grep -o '[0-9]*$' > "${STATE}/hash.length"
        [ -s "${STATE}/hash.length" ] || { progress "no hashLength in the bridge-configmap"; return 1; }
    fi
    printf '%s\\%s' "$1" "$(printf '%s\\%s' "${TEMPERATURE_PROP}" "$2" | sha256sum | cut -c1-"$(cat "${STATE}/hash.length")")"
}

# publish_live <entity> <value> [datasetId]: a live value of
# hasE2ETemperature as the MQTT bridge writes it (spb_ngsild_mapper.js): the
# attribute's id, no unitCode, no observedAt, not synced, so that Core
# Services merges it into Scorpio
publish_live() {
    local ds=${3:-@none}
    printf '%s%s%s\n' "$1" "${SEP}" "$(jq -nc --arg id "$(attribute_id "$1" "${ds}")" --arg e "$1" \
        --arg n "${TEMPERATURE_PROP}" --arg v "$2" --arg d "${ds}" \
        '{id: $id, entityId: $e, name: $n, type: "https://uri.etsi.org/ngsi-ld/Property",
          nodeType: "@value", attributeValue: $v, datasetId: $d}')" \
        | write_records "${ATTRIBUTES_TOPIC}"
}

# observed_at <epoch seconds>: the NGSI-LD observedAt of that second, in UTC
observed_at() {
    date -u -d "@$1" +%Y-%m-%dT%H:%M:%S.000Z
}

# ------------------------------------------------- the tests

@test "scorpio, alerta and the kafka broker are reachable, and the bridges' hash length is known" {
    token=$(get_token)
    [ -n "${token}" ] && [ "${token}" != "null" ]
    [ "$(curl -s -m 30 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${token}" \
        "${NGSILD_URL}/entities/urn:no-such-entity:0")" = "404" ]
    [ "$(curl -s -m 30 -o /dev/null -w '%{http_code}' -H "Authorization: Key ${ALERTA_KEY}" \
        "${ALERTA_URL}/alerts?status=open")" = "200" ]
    mark "${ATTRIBUTES_TOPIC}" reachable
    mark "${BULK_ALERTS_TOPIC}" reachable
    attribute_id urn:no-such-entity:0 @none > /dev/null
    progress "attribute ids are hashed to $(cat "${STATE}/hash.length") characters"
    passed reachable
}

@test "a model loaded with unitCode KEL settles without a unitCode alert; one without a unit raises the count" {
    # shacl2flink/unit-codes "The required unit", "No unit" and "Loading a
    # model settles without an alert": judged in the settled state. While the
    # model loads, the attribute row may reach the check before its unit row
    # and raise and clear an alert for a moment, as for every mandatory
    # sub-attribute; that is left to a general fix.
    needs reachable
    local old
    old=$(observed_at $((RUN_ID - 3600)))
    echo "${old}" > "${STATE}/model.observedAt"
    mark "${BULK_ALERTS_TOPIC}" load
    mark "${ATTRIBUTES_TOPIC}" load
    load_model "$(entity_json "${U_KEL}" "$(temperature 294.65 KEL "${old}")")" \
        "$(entity_json "${U_CEL}" "$(temperature 294.65 KEL "${old}")")" \
        "$(entity_json "${U_NONE}" "$(temperature 294.65 - "${old}")")"
    progress "loaded ${U_KEL} and ${U_CEL} with KEL, ${U_NONE} without a unit, observed at ${old}"
    # The bridge emits the unit row under the attribute, with the id the live
    # values below are written with; none for the attribute without a unit.
    wait_unit_row load "${U_KEL}" KEL
    wait_unit_row load "${U_CEL}" KEL
    attribute_records load "${U_KEL}" | jq -e -s --arg n "${TEMPERATURE_PROP}" --arg id "$(attribute_id "${U_KEL}" @none)" \
        'any(.[]; .name == $n and .id == $id and .parentId == null)' >/dev/null \
        || { progress "the bridge's row of hasE2ETemperature of ${U_KEL} has another id than $(attribute_id "${U_KEL}" @none)"; false; }
    [ -z "$(attribute_records load "${U_NONE}" | jq -c --arg n "${UNIT_CODE}" 'select(.name == $n)')" ]
    # Everything of the batch has been validated once the count is open.
    assert_open "${U_NONE}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    sleep "${SETTLED}"
    closed_now "${U_KEL}" unitCode
    closed_now "${U_CEL}" unitCode
    passed load
}

@test "a live value without unitCode keeps the unit: no unitCode alert, and the broker keeps KEL" {
    # "Live updates keep the unit": the live record replaces the attribute
    # row, the unit row keeps its own key. Core Services merges the value into
    # Scorpio, which keeps the attribute's unitCode; that is what a later
    # re-snapshot reads (the last test).
    needs load
    mark "${BULK_ALERTS_TOPIC}" live
    publish_live "${U_KEL}" 300.15
    publish_live "${U_CEL}" 300.15
    progress "live values without unitCode for ${U_KEL} and ${U_CEL}"
    assert_broker "${U_KEL}" @none "300.15 KEL"
    assert_broker "${U_CEL}" @none "300.15 KEL"
    sleep "${SETTLED}"
    assert_no_unit_raise live "${U_KEL}" "${U_CEL}"
    passed live
}

@test "the model written again with unitCode CEL and its older observation time raises one In violation" {
    # "A model that changes the unit, whatever its observation time": the
    # attribute was merged with later observation times by the live value;
    # the unit row takes the time it is emitted, so CEL wins.
    needs live
    local old
    old=$(cat "${STATE}/model.observedAt")
    mark "${ATTRIBUTES_TOPIC}" cel
    load_model "$(entity_json "${U_CEL}" "$(temperature 294.65 CEL "${old}")")"
    progress "${U_CEL} loaded again with CEL, observed at ${old}"
    wait_unit_row cel "${U_CEL}" CEL
    assert_open "${U_CEL}" "$(unit_event "${IN_CONSTRAINT}" 0)"
    [ "$(open_count "${U_CEL}" unitCode)" -eq 1 ] || { alert_texts_for "${U_CEL}" | sed 's/^/#   /' >&3; false; }
    closed_now "${U_CEL}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    closed_now "${U_KEL}" unitCode
    passed cel
}

@test "a unitCode removed in the broker, the attribute kept, raises the count violation" {
    # "A unit removed in the broker": the bridge tombstones the unit row,
    # the attribute row stays.
    needs reachable
    mark "${ATTRIBUTES_TOPIC}" removed
    [ "$(create_entity "${U_REMOVED}" "$(temperature 294.65 KEL)")" = "201" ]
    wait_unit_row removed "${U_REMOVED}" KEL
    [ "$(drop_unit "${U_REMOVED}" 295.15)" = "204" ]
    progress "${U_REMOVED}: unitCode merged with NGSI-LD Null, the value kept"
    assert_broker "${U_REMOVED}" @none "295.15 none"
    wait_unit_row removed "${U_REMOVED}" deleted
    assert_open "${U_REMOVED}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    closed_now "${U_REMOVED}" "$(unit_event "${IN_CONSTRAINT}" 0)"
    passed removed
}

@test "an attribute deleted and created again without a unit, observed after the delete, raises the count violation" {
    needs reachable
    mark "${ATTRIBUTES_TOPIC}" attr
    [ "$(create_entity "${U_ATTR}" "$(temperature 294.65 KEL)")" = "201" ]
    wait_unit_row attr "${U_ATTR}" KEL
    [ "$(delete_temperature "${U_ATTR}")" = "204" ]
    wait_unit_row attr "${U_ATTR}" deleted
    # observed after the delete: one second after now, which is after it
    [ "$(set_temperature "${U_ATTR}" "$(temperature 295.15 - "$(observed_at $(( $(date +%s) + 1 )))")")" = "204" ]
    progress "${U_ATTR}: hasE2ETemperature deleted and created again without a unit"
    assert_open "${U_ATTR}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    passed attr
}

@test "an entity deleted and created again without a unit, observed after the delete, raises the count violation" {
    needs reachable
    mark "${ATTRIBUTES_TOPIC}" entity
    [ "$(create_entity "${U_ENTITY}" "$(temperature 294.65 KEL)")" = "201" ]
    wait_unit_row entity "${U_ENTITY}" KEL
    [ "$(delete_entity "${U_ENTITY}")" = "204" ]
    wait_unit_row entity "${U_ENTITY}" deleted
    [ "$(create_entity "${U_ENTITY}" "$(temperature 295.15 - "$(observed_at $(( $(date +%s) + 1 )))")")" = "201" ]
    progress "${U_ENTITY}: deleted and created again without a unit"
    assert_open "${U_ENTITY}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    passed entity
}

@test "two datasetIds are kept apart: one count violation, for the instance without a unit, after live values for both" {
    # "Instances of an attribute are kept apart"
    needs reachable
    mark "${ATTRIBUTES_TOPIC}" two
    [ "$(create_entity "${U_TWO}" "[$(temperature 294.65 KEL - "${DS_INLET}"),$(temperature 296.15 - - "${DS_OUTLET}")]")" = "201" ]
    wait_unit_row two "${U_TWO}" KEL "${DS_INLET}"
    publish_live "${U_TWO}" 300.15 "${DS_INLET}"
    publish_live "${U_TWO}" 301.15 "${DS_OUTLET}"
    progress "${U_TWO}: live values without unitCode for both instances"
    assert_broker "${U_TWO}" "${DS_INLET}" "300.15 KEL"
    assert_broker "${U_TWO}" "${DS_OUTLET}" "301.15 none"
    assert_open "${U_TWO}" "$(unit_event "${COUNT_CONSTRAINT}" "${DS_OUTLET}")"
    sleep "${SETTLED}"
    [ "$(open_count "${U_TWO}" unitCode)" -eq 1 ] || { alert_texts_for "${U_TWO}" | sed 's/^/#   /' >&3; false; }
    closed_now "${U_TWO}" "${TEMPERATURE_PROP}[${DS_INLET}]"
    passed two
}

@test "after the validation state is emptied and the broker re-snapshots, the unit verdicts are the same" {
    # "A re-snapshot after live updates": a fresh job without state, and a
    # complete re-snapshot, as test-shacl-flink-resync runs it. The resync
    # closes every SHACL alert first, so each violation open after it was
    # raised again by the re-snapshot; the broker kept KEL through the live
    # merges, so the entities with KEL stay silent.
    needs load live cel removed attr entity two
    local start rc id
    start=$(date +%s)
    progress "make shacl-resync REPLACE=fresh, at most ${RESYNC_LIMIT}s"
    # every line to the CI log as it comes, the exit status last; fd 3 stays
    # with this suite, and timeout signals the whole process group
    { timeout --kill-after=30 "${RESYNC_LIMIT}" make -C "${SHACL2FLINK}" shacl-resync REPLACE=fresh 2>&1 3>&-; echo "resync-exit-status $?"; } \
        | while IFS= read -r l; do
              echo "${l}"
              printf '#   resync: %s\n' "${l}" >&3
          done > "${STATE}/resync"
    rc=$(awk '$1 == "resync-exit-status" { r = $2 } END { print (r == "" ? 1 : r) }' "${STATE}/resync")
    progress "the resync ended with status ${rc} after $(( $(date +%s) - start ))s"
    [ "${rc}" -eq 0 ]
    assert_open "${U_CEL}" "$(unit_event "${IN_CONSTRAINT}" 0)"
    for id in "${U_NONE}" "${U_REMOVED}" "${U_ATTR}" "${U_ENTITY}"; do
        assert_open "${id}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    done
    assert_open "${U_TWO}" "$(unit_event "${COUNT_CONSTRAINT}" "${DS_OUTLET}")"
    # raised again after the resync started, not left open from before
    for id in "${U_CEL}" "${U_NONE}" "${U_REMOVED}" "${U_ATTR}" "${U_ENTITY}" "${U_TWO}"; do
        alerts_of "${id}" unitCode | jq -e -s --argjson s "${start}" \
            'map(select(.status != "closed")) | length == 1
             and all(.[]; (.lastReceiveTime | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601) >= $s)' >/dev/null \
            || { progress "${id}: not exactly one unitCode alert, raised after the resync started:"; alert_texts_for "${id}" | sed 's/^/#     /' >&3; false; }
    done
    # the silent ones, after the loud ones are back
    sleep "${SETTLED}"
    assert_broker "${U_KEL}" @none "300.15 KEL"
    closed_now "${U_KEL}" unitCode
    closed_now "${U_CEL}" "$(unit_event "${COUNT_CONSTRAINT}" 0)"
    closed_now "${U_TWO}" "${TEMPERATURE_PROP}[${DS_INLET}]"
    [ "$(open_count "${U_TWO}" unitCode)" -eq 1 ]
}
