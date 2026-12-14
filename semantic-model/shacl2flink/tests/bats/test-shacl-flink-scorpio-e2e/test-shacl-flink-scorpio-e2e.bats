#!/usr/bin/env bats
# Copyright (c) 2026 Intel Corporation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

# End-to-end tests driven through Scorpio, and read back from Alerta.
#
# test-shacl-flink-e2e publishes to iff.ngsild.entities and
# iff.ngsild.attributes directly, so that a failure there points at Flink and
# the generated SQL rather than at everything upstream of it. This file starts
# one layer up and finishes one layer further down: entities are created and
# deleted with the NGSI-LD API, and the assertions are made against the alerts
# an operator actually looks at.
#
# Between those two ends lie Postgres, the Debezium connector, the
# debezium-bridge and the alerta-bridge -- the part of the chain that has to
# turn "the operator deleted this entity" into the records Flink consumes, and
# Flink's retraction back into a closed alert. Neither end is exercised by the
# Kafka-level suite, and both have been the cause of alerts that would not go
# away. The question these tests answer is the one that gets asked in
# practice: I deleted the entity, why is the alert still there?
#
# Like its sibling, this file is not run from test/bats. It is driven by
# `make test-flink-e2e`, which compiles and deploys tests/e2e-kms first, so
# every shape asserted here comes from that KMS and nothing else.

DEBUG=${DEBUG:-false}
NAMESPACE=${NAMESPACE:-iff}

# The ingress names that test/setup-local-ingress.sh puts in /etc/hosts. The
# Kafka-level suite reaches its topics with kubefwd; these three services are
# published, so no forwarding is needed.
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth/realms}
NGSILD_URL=${NGSILD_URL:-http://ngsild.local/ngsi-ld/v1}
ALERTA_URL=${ALERTA_URL:-http://alerta.local/api}

CLIENT_ID=scorpio
REALM_USER=realm_user
USER_SECRET=secret/credential-iff-realm-user-iff

CONTEXT=https://industryfusion.github.io/contexts/staging/example/v0.2/context.jsonld
E2E=https://industryfusion.github.io/contexts/example/v0/base_entities
MACHINE_TYPE=${E2E}/E2EMachine
LINKED_TYPE=${E2E}/E2ELinkedMachine
CARTRIDGE_TYPE=${E2E}/E2ECartridge
CARTRIDGE_REL=${E2E}/hasE2ECartridge
# A node shape on a relationship's object (openspec gh-985).
OWNER_TYPE=${E2E}/E2EOwner
PART_TYPE=${E2E}/E2EPart
PART_REL=${E2E}/hasE2EPart
LEVEL_PROP=${E2E}/hasE2ELevel
NODE_CONSTRAINT=NodeConstraintComponent

# The constraint components as they appear in an alert's event field, which is
# where a shacl alert says which check it came from.
COUNT_CONSTRAINT=CountConstraintComponent
CLASS_CONSTRAINT=ClassConstraintComponent
SPARQL_CONSTRAINT=SPARQLConstraintComponent

# The knowledge-backed state, and two values from tests/e2e-kms/knowledge.ttl:
# e2e_state_GOOD is isValidForE2E the focus class, e2e_state_ELSEWHERE only an
# unrelated one. Deciding which is which means walking rdfs:subClassOf* through
# the rdf table, so this pair is the only thing in the suite that reaches the
# knowledge at all.
KNOWN_STATE_PROP=${E2E}/hasE2EKnownState
KNOWLEDGE_TYPE=${E2E}/E2EKnowledgeMachine
STATE_GOOD=${E2E}/e2e_state_GOOD
STATE_ELSEWHERE=${E2E}/e2e_state_ELSEWHERE

# A fresh id per run. Alerts are keyed by resource, and a resource that already
# carries a closed alert from an earlier run would let a test pass on history
# rather than on what this run produced.
# The whole-model cycle uses fixed ids, because the point of it is deploying
# and redeploying the SAME model instance rather than a fresh one each round.
CYCLE_MODEL="${BATS_TEST_DIRNAME}/model-cycle.jsonld"
CYCLE_GOOD="urn:e2e-cycle-good:1"
CYCLE_NOSTATE="urn:e2e-cycle-nostate:1"
CYCLE_CARTRIDGE="urn:e2e-cycle-cartridge:1"
CYCLE_LINKED="urn:e2e-cycle-linked:1"
CYCLE_DANGLING="urn:e2e-cycle-dangling:1"
CYCLE_IDS="${CYCLE_GOOD} ${CYCLE_NOSTATE} ${CYCLE_CARTRIDGE} ${CYCLE_LINKED} ${CYCLE_DANGLING}"

RUN_ID=$(date +%s)
TEST_MISSING="urn:e2e-scorpio-missing:${RUN_ID}"
TEST_LINKED="urn:e2e-scorpio-linked:${RUN_ID}"
TEST_NODE_OWNER="urn:e2e-scorpio-node-owner:${RUN_ID}"
TEST_NODE_PART="urn:e2e-scorpio-node-part:${RUN_ID}"
TEST_TARGET="urn:e2e-scorpio-target:${RUN_ID}"
TEST_RECREATE="urn:e2e-scorpio-recreate:${RUN_ID}"
TEST_SPARQL="urn:e2e-scorpio-sparql:${RUN_ID}"
TEST_HORIZON="urn:e2e-scorpio-horizon:${RUN_ID}"

# An aggregate over the attribute history with a time horizon (#1263):
# E2EReadingsOfTheLastHourShape writes the number of hasE2EReading versions
# observed within one hour of the newest one into hasE2EReadingCount, and
# E2EHorizonMachineShape alerts when that count is above 1.
HORIZON_TYPE=${E2E}/E2EHorizonMachine
READING_PROP=${E2E}/hasE2EReading
READING_COUNT_PROP=${E2E}/hasE2EReadingCount
# FILTER NOT EXISTS inside an aggregating rule (#1267): E2EReadingsUnlikeTheReferenceShape
TEST_EXISTS="urn:e2e-scorpio-exists:${RUN_ID}"
EXISTS_TYPE=${E2E}/E2EExistsMachine
EXISTS_READING_PROP=${E2E}/hasE2EExistsReading
EXISTS_REFERENCE_PROP=${E2E}/hasE2EReference
EXISTS_COUNT_PROP=${E2E}/hasE2EExistsCount
MAXINCLUSIVE_CONSTRAINT=MaxInclusiveConstraintComponent

# Numbers as JSON-LD 1.1 types them (#958), one entity each:
# name|attribute|value as written. Loud ones must raise a datatype alert,
# silent ones must not.
DATATYPE_CONSTRAINT=DatatypeConstraintComponent
NUMBER_TYPE=${E2E}/E2ENumberMachine
XSD=http://www.w3.org/2001/XMLSchema#
NUMBER_LOUD=(
    'double-plain-whole|hasE2EDouble|80'
    'double-plain-whole-dot|hasE2EDouble|80.0'
    'double-plain-zero|hasE2EDouble|0.0'
    "double-declared-integer|hasE2EDouble|{\"@value\":80,\"@type\":\"${XSD}integer\"}"
    'double-string-digits|hasE2EDouble|"80"'
    'double-string-zero|hasE2EDouble|"0"'
    'integer-plain-fraction|hasE2EInteger|80.5'
    "integer-declared-double|hasE2EInteger|{\"@value\":80,\"@type\":\"${XSD}double\"}"
    # Shapes without sh:nodeKind (#1097).
    'bare-double-text|hasE2EBareDouble|"abc"'
    'bare-double-whole|hasE2EBareDouble|80'
    'bare-double-iri|hasE2EBareDouble|{"@id":"urn:e2e:iri"}'
    'bare-number-text|hasE2EBareNumber|"abc"'
    "bare-decimal-double|hasE2EBareDecimal|{\"@value\":80.5,\"@type\":\"${XSD}double\"}"
    'bare-string-iri|hasE2EBareString|{"@id":"urn:e2e:iri"}'
)
NUMBER_SILENT=(
    'double-plain-fraction|hasE2EDouble|80.5'
    'double-plain-1e21|hasE2EDouble|1e21'
    'double-plain-small|hasE2EDouble|1.5e-7'
    "double-declared-whole|hasE2EDouble|{\"@value\":80,\"@type\":\"${XSD}double\"}"
    "double-declared-zero|hasE2EDouble|{\"@value\":0.0,\"@type\":\"${XSD}double\"}"
    'double-string-dot|hasE2EDouble|"80.0"'
    'integer-plain-whole-dot|hasE2EInteger|80.0'
    'integer-string-digits|hasE2EInteger|"80"'
    'bare-double-fraction|hasE2EBareDouble|80.5'
    'bare-number-whole|hasE2EBareNumber|80'
    'bare-number-fraction|hasE2EBareNumber|80.5'
    "bare-decimal|hasE2EBareDecimal|{\"@value\":\"80.5\",\"@type\":\"${XSD}decimal\"}"
    'bare-string-text|hasE2EBareString|"abc"'
)
# A Relationship on an attribute whose shape states only a datatype (#1097):
# it has no value, so no alert of either component.
NUMBER_RELATIONSHIP="urn:e2e-number-bare-relationship:${RUN_ID}"
NODEKIND_CONSTRAINT=NodeKindConstraintComponent

# A datatype without sh:nodeKind beside and inside connectives (#1097). Three
# entities hold every case, each attribute of one its own:
# entity|attribute|its NGSI-LD value|component and instance that must alert|the same that must not.
# A component without an instance is the one of a connective, whose event has none.
DATATYPE_TYPE=${E2E}/E2EDatatypeMachine
BARE_DS="urn:iff:datasetId:e2e1"
BARE_DC=DatatypeConstraintComponent
BARE_NC=NodeKindConstraintComponent
BARE_CASES=(
    "a|hasE2EPlain|[{\"type\":\"Property\",\"value\":80.5},{\"type\":\"Property\",\"value\":\"abc\",\"datasetId\":\"${BARE_DS}\"}]|${BARE_DC}[${BARE_DS}]|${BARE_DC}[0]"
    "a|hasE2ENotFive|{\"type\":\"Property\",\"value\":\"abc\"}|${BARE_DC}[0]|"
    "a|hasE2EEither|[{\"type\":\"Property\",\"value\":1},{\"type\":\"Property\",\"value\":80.5,\"datasetId\":\"${BARE_DS}\"}]||${BARE_DC}[0] ${BARE_DC}[${BARE_DS}] OrConstraintComponent"
    "a|hasE2EBoth|{\"type\":\"Property\",\"value\":1}|${BARE_DC}[0]|"
    "a|hasE2EOpen|{\"type\":\"Property\",\"value\":{\"@id\":\"urn:e2e:iri\"}}||${BARE_DC}[0]"
    "a|hasE2EText|{\"type\":\"GeoProperty\",\"value\":{\"type\":\"Point\",\"coordinates\":[1.0,2.0]}}|${BARE_DC}[0]|${BARE_NC}[0]"
    "a|hasE2EKind|{\"type\":\"Property\",\"value\":{\"@id\":\"urn:e2e:iri\"}}|${BARE_NC}[0]|"
    "a|hasE2EAnyText|{\"type\":\"Property\",\"value\":{\"@value\":\"hallo\",\"@language\":\"de\"}}||${BARE_DC}[0]"
    "a|hasE2EFlag|{\"type\":\"Property\",\"value\":{\"@value\":\"1\",\"@type\":\"${XSD}boolean\"}}||${BARE_DC}[0]"
    "a|hasE2EOff|{\"type\":\"Property\",\"value\":\"abc\"}||${BARE_DC}[0]"
    "b|hasE2EPlain|{\"type\":\"Property\",\"value\":{\"@value\":\"INF\",\"@type\":\"${XSD}double\"}}||${BARE_DC}[0]"
    "b|hasE2ENotFive|{\"type\":\"Property\",\"value\":5}|${BARE_DC}[0] NotConstraintComponent|"
    "b|hasE2EEither|{\"type\":\"Property\",\"value\":\"abc\"}|${BARE_DC}[0]|"
    "b|hasE2EText|{\"type\":\"ListProperty\",\"valueList\":[\"abc\"]}||${BARE_DC}[0] ${BARE_NC}[0]"
    "b|hasE2EAnyText|{\"type\":\"Property\",\"value\":{\"@value\":80,\"@type\":\"${XSD}double\"}}|${BARE_DC}[0]|"
    "b|hasE2EFlag|{\"type\":\"JsonProperty\",\"json\":{\"a\":\"b\"}}||${BARE_DC}[0] ${BARE_NC}[0]"
    "c|hasE2EPlain|{\"type\":\"Property\",\"value\":{\"@value\":\"NaN\",\"@type\":\"${XSD}double\"}}||${BARE_DC}[0]"
    "c|hasE2ENotFive|{\"type\":\"Property\",\"value\":6.5}||${BARE_DC}[0] NotConstraintComponent"
    "c|hasE2EFlag|{\"type\":\"Property\",\"value\":\"abc\"}|${BARE_DC}[0]|"
    # sh:not judged per instance (#1176): the default instance is 5 and violates it, the other
    # one does not. Judged over both together, as before, the NOT raised nothing. 5 is an
    # integer, so its instance fails the datatype too, as in b; 6.5 meets both.
    "d|hasE2ENotFive|[{\"type\":\"Property\",\"value\":5},{\"type\":\"Property\",\"value\":6.5,\"datasetId\":\"${BARE_DS}\"}]|${BARE_DC}[0] NotConstraintComponent|${BARE_DC}[${BARE_DS}]"
)

# Forms of SPARQL constraints (#1107): name|shapes that alert|attributes. Every
# other query shape stays silent on the entity.
QUERY_TYPE=${E2E}/E2EQueryMachine
QUERY_SHAPES="Declared AnyAttribute Numbers OptionalFirst OptionalFilter SameAttribute Message SubclassStar SubclassStarNot SubclassStarConst"
QUERY_CASES=(
    "declared|Declared|\"${E2E}/hasE2ESpare\":{\"type\":\"Relationship\",\"object\":\"urn:e2e-query-nine:${RUN_ID}\"}"
    "note|AnyAttribute|\"${E2E}/hasE2ENote\":{\"type\":\"Property\",\"value\":\"forbidden\"}"
    "nine||\"${E2E}/hasE2EUpper\":{\"type\":\"Property\",\"value\":10},\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":9}"
    "ten|Numbers OptionalFilter|\"${E2E}/hasE2EUpper\":{\"type\":\"Property\",\"value\":9},\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":10}"
    "hundred|Numbers OptionalFirst OptionalFilter|\"${E2E}/hasE2EUpper\":{\"type\":\"Property\",\"value\":20},\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":100}"
    "upper|SameAttribute Message|\"${E2E}/hasE2EUpper\":{\"type\":\"Property\",\"value\":60}"
    "message|SameAttribute Message|\"${E2E}/hasE2EUpper\":{\"type\":\"Property\",\"value\":70},\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":9}"
    # rdfs:subClassOf* to an IRI the knowledge does not name as a class: its zero-length step (#1144)
    "notaclass|SubclassStar SubclassStarConst|\"${E2E}/hasE2EOpen\":{\"type\":\"Property\",\"value\":{\"@id\":\"${E2E}/E2ENotAClass\"}}"
    "anotheriri|SubclassStarNot|\"${E2E}/hasE2EOpen\":{\"type\":\"Property\",\"value\":{\"@id\":\"${E2E}/E2EAnotherIri\"}}"
)
# A target class the knowledge does not declare (#1144)
UNDECLARED_TYPE=${E2E}/E2EUndeclaredMachine
# SPARQL_ENGINE=ladder (alpha) deploys the whole KMS: the shapes the ladder
# refuses run on classic (#1401), and every case expects the same alerts.
# The rule EURange (gh-1300-opcua-rulesets): a value against the JSON range of
# its sub-attribute opcua:hasEURange, through Scorpio and the bridge.
EURANGE_TYPE=${E2E}/E2EEURangeMachine
# A type no shape targets: the rule's target is an attribute (sh:targetSubjectsOf).
EURANGE_DEVICE_TYPE=${E2E}/E2EEURangeDevice
EURANGE_PROP=http://opcfoundation.org/UA/hasEURange
# The value of an attribute with the JSON range of its EURange, and its other
# sub-attributes (a variable of a variable, written by eurange_json too), if any.
eurange_json() {
    local prop=$1 value=$2 range=$3 subs=${4:+,$4}
    printf '"%s/%s":{"type":"Property","value":%s,"%s":{"type":"JsonProperty","json":{"xsd:Body":{"xsd:Range":%s}}}%s}' \
        "${E2E}" "${prop}" "${value}" "${EURANGE_PROP}" "${range}" "${subs}"
}
# A new value of an attribute with its range (and its sub-attributes): posting
# the value alone would replace the attribute instance and drop them.
set_eurange_value() {
    local id=$1 prop=$2 value=$3 range=$4 subs=${5:-}
    printf '{"@context":"%s",%s}' "${CONTEXT}" "$(eurange_json "${prop}" "${value}" "${range}" "${subs}")" \
        | curl -s -o /dev/null -w '%{http_code}' -X POST \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/${id}/attrs"
}
# The deactivated rule (gh-1300): E2EListMachineShape forbids what it would write.
LIST_TYPE=${E2E}/E2EListMachine
# The text E2EQueryMessageShape builds with CONCAT and STR (#1111): name|text.
QUERY_MESSAGES=(
    "upper|upper \"60\" > <limit> {50}, no lower, a \"machine\" <q> / a \"machine\" <q>, next 61"
    "message|upper \"70\" > <limit> {50}, lower's 9, half 4.5, a \"machine\" <q> / a \"machine\" <q>, next 71"
)

# sh:hasValue with a number (#965), one entity per value written:
# name|value as written|attributes that must alert|attributes that must not.
# The entity holds the value on every attribute it lists. The attributes
# require hasE2EDecimalValue 80.0 (an xsd:decimal), hasE2EIntegerValue 80,
# hasE2EFractionValue 80.5, hasE2EStringValue "1.0" and hasE2EOneText "1"
# (strings, compared with the text the platform sends, #1044) and
# hasE2ETrueValue true (a boolean, met by the same boolean, #1045),
# hasE2EYearValue "2020"^^xsd:gYear (another datatype, compared like a string
# constant) and hasE2ENaNText "NaN" (no text the platform sends for a number).
HASVALUE_CONSTRAINT=HasValueConstraintComponent
HASVALUE_TYPE=${E2E}/E2EHasValueMachine
HASVALUE_CASES=(
    'plain-whole|80|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue'
    'plain-whole-dot|80.0|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue'
    "declared-double-whole|{\"@value\":80,\"@type\":\"${XSD}double\"}|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue"
    "declared-double-fraction|{\"@value\":80.5,\"@type\":\"${XSD}double\"}|hasE2EDecimalValue hasE2EIntegerValue|hasE2EFractionValue"
    "declared-integer|{\"@value\":80,\"@type\":\"${XSD}integer\"}|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue"
    'plain-fraction|80.5|hasE2EDecimalValue hasE2EIntegerValue|hasE2EFractionValue'
    'string-dot|"80.0"|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue'
    'string-digits|"80"|hasE2EFractionValue|hasE2EDecimalValue hasE2EIntegerValue'
    'string-text|"eighty"|hasE2EDecimalValue hasE2EIntegerValue hasE2EFractionValue|'
    'string-one-dot|"1.0"|hasE2EOneText|hasE2EStringValue'
    'string-one|"1"|hasE2EStringValue hasE2ETrueValue|hasE2EOneText'
    'plain-one|1|hasE2EStringValue hasE2ETrueValue|hasE2EOneText'
    'plain-one-dot|1.0|hasE2EStringValue|hasE2EOneText'
    "declared-double-one|{\"@value\":1,\"@type\":\"${XSD}double\"}|hasE2EStringValue|hasE2EOneText"
    "declared-integer-one|{\"@value\":1,\"@type\":\"${XSD}integer\"}|hasE2EStringValue|hasE2EOneText"
    'plain-true|true||hasE2ETrueValue'
    'plain-false|false|hasE2ETrueValue|'
    "declared-boolean-one|{\"@value\":\"1\",\"@type\":\"${XSD}boolean\"}||hasE2ETrueValue"
    "declared-boolean-zero|{\"@value\":\"0\",\"@type\":\"${XSD}boolean\"}|hasE2ETrueValue|"
    'string-true|"true"||hasE2ETrueValue'
    'string-true-capital|"True"|hasE2ETrueValue|'
    'plain-year|2020||hasE2EYearValue'
    'string-year|"2020"||hasE2EYearValue'
    "declared-year|{\"@value\":\"2020\",\"@type\":\"${XSD}gYear\"}||hasE2EYearValue"
    'plain-zero|0|hasE2ENaNText|'
    'string-nan|"NaN"||hasE2ENaNText'
)

# On an idle cluster an alert appears about five seconds after the create and
# closes about five seconds after the delete. The timeout is set two orders of
# magnitude above that so a loaded runner cannot fail the suite, while a real
# regression -- an alert that never clears -- still terminates it.
TIMEOUT=${TIMEOUT:-180}
POLL=5

# The CI runner has been observed to lack these /etc/hosts entries by the
# time this suite runs, although setup-local-ingress.sh appended them during
# installation -- the main e2e step's kubefwd rewrites /etc/hosts and its
# restore has eaten them deterministically (curl exit 6 on every Scorpio
# call, two consecutive runs). prepare-platform.sh makes /etc/hosts
# group-writable on the runner for exactly this kind of repair; on a
# developer box the entries exist and this is a no-op. The derivation
# mirrors setup-local-ingress.sh.
setup_file() {
    if ! getent hosts ngsild.local > /dev/null; then
        echo "# ngsild.local does not resolve; repairing /etc/hosts" >&3
        local ingress_ip=""
        for _ in $(seq 1 30); do
            ingress_ip=$(kubectl -n "${NAMESPACE}" get ingress/keycloak-iff-ingress \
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
    ALERTA_KEY=$(kubectl -n "${NAMESPACE}" get secret alerta \
        -o jsonpath='{.data.alerta-admin-key}' | base64 -d)
}

teardown() {
    for id in "${TEST_MISSING}" "${TEST_LINKED}" "${TEST_TARGET}" "${TEST_RECREATE}" \
              "${TEST_SPARQL}" "${TEST_NODE_OWNER}" "${TEST_NODE_PART}" "${TEST_HORIZON}" \
              "${TEST_EXISTS}" ${CYCLE_IDS}; do
        delete_entity "${id}" >/dev/null 2>&1 || true
    done
    local spec
    for spec in "${NUMBER_LOUD[@]}" "${NUMBER_SILENT[@]}"; do
        delete_entity "urn:e2e-number-${spec%%|*}:${RUN_ID}" >/dev/null 2>&1 || true
    done
    delete_entity "${NUMBER_RELATIONSHIP}" >/dev/null 2>&1 || true
    for spec in a b c; do
        delete_entity "urn:e2e-bare-${spec}:${RUN_ID}" >/dev/null 2>&1 || true
    done
    for spec in "${QUERY_CASES[@]}"; do
        delete_entity "urn:e2e-query-${spec%%|*}:${RUN_ID}" >/dev/null 2>&1 || true
    done
    for spec in "${HASVALUE_CASES[@]}"; do
        delete_entity "urn:e2e-hasvalue-${spec%%|*}:${RUN_ID}" >/dev/null 2>&1 || true
    done
    for spec in high low; do
        delete_entity "urn:e2e-undeclared-${spec}:${RUN_ID}" >/dev/null 2>&1 || true
    done
}

# Function definitions

get_password() {
    kubectl -n "${NAMESPACE}" get "${USER_SECRET}" -o jsonpath='{.data.password}' | base64 -d
}

# Fetched per request rather than once per test: the tests can run for minutes
# and an expired token would surface as an unexplained 401 halfway through.
get_token() {
    local password
    password=$(get_password)
    curl -s -d "client_id=${CLIENT_ID}" -d "username=${REALM_USER}" \
        -d "password=${password}" -d 'grant_type=password' \
        "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq -r '.access_token'
}

# create_entity <id> <type> [extra-json-members]
create_entity() {
    local id=$1 type=$2 extra=${3:-} body
    if [ -n "${extra}" ]; then
        body=$(printf '{"@context":"%s","id":"%s","type":"%s",%s}' \
            "${CONTEXT}" "${id}" "${type}" "${extra}")
    else
        body=$(printf '{"@context":"%s","id":"%s","type":"%s"}' \
            "${CONTEXT}" "${id}" "${type}")
    fi
    echo "${body}" | curl -s -o /dev/null -w '%{http_code}' -X POST \
        -H "Authorization: Bearer $(get_token)" \
        -H 'Content-Type: application/ld+json' \
        --data-binary @- "${NGSILD_URL}/entities/"
}

# A relationship to <target>, as the extra member of a create_entity body.
relationship_json() {
    printf '"%s":{"type":"Relationship","object":"%s"}' "$1" "$2"
}

# A Property whose value is an IRI, which is what a knowledge lookup needs: the
# SPARQL constraint resolves the value against the ontology, and a literal
# could never match.
iri_property_json() {
    printf '"%s":{"type":"Property","value":{"@id":"%s"}}' "$1" "$2"
}

# Replace the default instance of an attribute on an existing entity.
set_iri_property() {
    local id=$1 prop=$2 value=$3
    printf '{"@context":"%s",%s}' "${CONTEXT}" "$(iri_property_json "${prop}" "${value}")" \
        | curl -s -o /dev/null -w '%{http_code}' -X POST \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/${id}/attrs"
}

# Replace the default instance of a Property holding a JSON value (a number here).
set_property() {
    local id=$1 prop=$2 value=$3
    printf '{"@context":"%s","%s":{"type":"Property","value":%s}}' "${CONTEXT}" "${prop}" "${value}" \
        | curl -s -o /dev/null -w '%{http_code}' -X POST \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/${id}/attrs"
}

# A Property observed at a given time, as the extra member of a create_entity body.
observed_property_json() {
    printf '"%s":{"type":"Property","value":%s,"observedAt":"%s"}' "$1" "$2" "$3"
}

# Replace the default instance of a Property with a value observed at a given time.
set_observed_property() {
    local id=$1 prop=$2 value=$3 observed=$4
    printf '{"@context":"%s",%s}' "${CONTEXT}" "$(observed_property_json "${prop}" "${value}" "${observed}")" \
        | curl -s -o /dev/null -w '%{http_code}' -X POST \
            -H "Authorization: Bearer $(get_token)" \
            -H 'Content-Type: application/ld+json' \
            --data-binary @- "${NGSILD_URL}/entities/${id}/attrs"
}

# observed_at <epoch seconds>: the NGSI-LD observedAt of that second, in UTC.
observed_at() {
    date -u -d "@$1" +%Y-%m-%dT%H:%M:%S.000Z
}

# The value of a Property of an entity in Scorpio, for failure diagnostics.
property_value() {
    curl -s -H "Authorization: Bearer $(get_token)" -H 'Accept: application/json' \
        "${NGSILD_URL}/entities/$1" \
        | jq -r --arg p "$2" '.[$p] | if type == "array" then .[0] else . end | .value? // "none"'
}

delete_entity() {
    curl -s -o /dev/null -w '%{http_code}' -X DELETE \
        -H "Authorization: Bearer $(get_token)" "${NGSILD_URL}/entities/$1"
}

# Deploy the whole model instance in one batch, the way an operator does.
#
# The response body matters as much as the status. A batch upsert answers 207
# when it created some entities and rejected others, which is how a model with
# an unparseable observedAt came to be half-deployed for weeks without anything
# looking wrong -- the missing entity showed up as dangling relationships on
# the ones that did load. Treat a partial success as a failure.
upsert_model() {
    local body code
    body=$(curl -s -w '\n%{http_code}' -X POST \
        -H "Authorization: Bearer $(get_token)" \
        -H 'Content-Type: application/ld+json' \
        --data-binary @"${CYCLE_MODEL}" "${NGSILD_URL}/entityOperations/upsert")
    code=$(echo "${body}" | tail -1)
    if [ "${code}" = "207" ]; then
        echo "# model upsert was only partially applied:" >&3
        echo "${body}" | head -n -1 | sed 's/^/#   /' >&3
        return 1
    fi
    case "${code}" in
        200|201|204) return 0 ;;
        *) echo "# model upsert -> HTTP ${code}" >&3
           echo "${body}" | head -n -1 | sed 's/^/#   /' >&3
           return 1 ;;
    esac
}

delete_model() {
    local id code
    for id in ${CYCLE_IDS}; do
        code=$(delete_entity "${id}")
        case "${code}" in
            204|404) ;;
            *) echo "# DELETE ${id} -> HTTP ${code}" >&3; return 1 ;;
        esac
    done
}

# What the fixture is built to produce: two violations and three silent
# entities. Asserting the silent ones matters as much as the loud ones --
# a deployment that alerts on everything would satisfy a one-sided check.
assert_model_alerting() {
    assert_alert "${CYCLE_NOSTATE}" "${COUNT_CONSTRAINT}"
    # A CLASS violation, not a count. The relationship INSTANCE exists --
    # whether its target does is the class check's question -- so minCount
    # sees one value node and is satisfied, while sh:class fails for a
    # target that is missing exactly as for one of the wrong type: since the
    # sh:class fix, a NULL-resolving target fires the class check instead of
    # slipping through as "no entity, nothing to compare". SHACL agrees with
    # this split: sh:minCount counts value nodes, sh:class validates them,
    # and the SQLite oracle reports the same component. An earlier version
    # asserted the count here, reasoning a never-created id "resolves to
    # nothing"; measured on a clean cluster after the fix, the class
    # component is what actually raises -- within seconds.
    assert_alert "${CYCLE_DANGLING}" "${CLASS_CONSTRAINT}"
    assert_no_alert "${CYCLE_GOOD}"
    assert_no_alert "${CYCLE_LINKED}"
    assert_no_alert "${CYCLE_CARTRIDGE}"
}

assert_model_silent() {
    local id
    for id in ${CYCLE_IDS}; do
        assert_no_alert "${id}"
    done
}

# open_alerts_for <resource> [event-substring]
#
# Counting every alert on a resource would let an unrelated violation stand in
# for the one under test, and a shape usually constrains more than one path, so
# there is generally one available to do it. The event names the constraint
# component and the path it fired on, so naming it is what makes the assertion
# specific. Leave it out only where the claim really is "nothing at all is open
# on this resource" -- which is exactly the claim to make about an entity that
# has been deleted.
open_alerts_for() {
    curl -s -H "Authorization: Key ${ALERTA_KEY}" "${ALERTA_URL}/alerts?status=open" \
        | jq --arg r "$1" --arg e "${2:-}" \
            '[.alerts[] | select(.resource == $r)
                        | select($e == "" or (.event | contains($e)))] | length'
}

# Every open alert on a resource, one per line, for failure diagnostics.
alert_texts_for() {
    curl -s -H "Authorization: Key ${ALERTA_KEY}" "${ALERTA_URL}/alerts?status=open" \
        | jq -r --arg r "$1" '.alerts[] | select(.resource == $r) | "\(.event): \(.text)"'
}

# Assert an open alert "<event>: <text>" shows up, printing what Alerta holds if none does.
assert_alert_text() {
    local resource=$1 event=$2 text=$3 waited=0
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        alert_texts_for "${resource}" | grep -F -x -q "${event}: ${text}" && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    echo "# no alert text \"${event}: ${text}\" on ${resource} within ${TIMEOUT}s; open now:" >&3
    alert_texts_for "${resource}" | sed 's/^/#   /' >&3 || true
    return 1
}

# Assert a matching alert shows up, printing what Alerta holds if none does.
assert_alert() {
    local resource=$1 event=${2:-} waited=0
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        [ "$(open_alerts_for "${resource}" "${event}")" -gt 0 ] && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    echo "# no ${event:-shacl} alert on ${resource} within ${TIMEOUT}s; open now:" >&3
    alert_texts_for "${resource}" | sed 's/^/#   /' >&3 || true
    return 1
}

# Assert the matching alerts close -- the assertion this file exists for.
assert_no_alert() {
    local resource=$1 event=${2:-} waited=0
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        [ "$(open_alerts_for "${resource}" "${event}")" -eq 0 ] && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    echo "# alerts on ${resource} still open after ${TIMEOUT}s:" >&3
    alert_texts_for "${resource}" | sed 's/^/#   /' >&3
    return 1
}

@test "scorpio and alerta are reachable with the platform credentials" {
    token=$(get_token)
    [ -n "${token}" ] && [ "${token}" != "null" ]
    code=$(curl -s -o /dev/null -w '%{http_code}' \
        -H "Authorization: Bearer ${token}" "${NGSILD_URL}/entities/urn:no-such-entity:0")
    # 404 is the healthy answer here: authenticated, and the entity is absent.
    [ "${code}" = "404" ]
    code=$(curl -s -o /dev/null -w '%{http_code}' \
        -H "Authorization: Key ${ALERTA_KEY}" "${ALERTA_URL}/alerts?status=open")
    [ "${code}" = "200" ]
}

@test "an entity created in scorpio raises an alert, and deleting it clears the alert" {
    # The plainest statement of the reported problem. An E2EMachine must carry
    # exactly one hasE2EState; created without one it violates its shape, and
    # once the entity is gone there is nothing left to violate it.
    code=$(create_entity "${TEST_MISSING}" "${MACHINE_TYPE}")
    [ "${code}" = "201" ]
    echo "# created ${TEST_MISSING} without its mandatory attribute" >&3
    assert_alert "${TEST_MISSING}" "${COUNT_CONSTRAINT}"

    code=$(delete_entity "${TEST_MISSING}")
    [ "${code}" = "204" ]
    echo "# deleted ${TEST_MISSING} in scorpio" >&3
    assert_no_alert "${TEST_MISSING}"
}

@test "deleting the entity a relationship points at alerts, and restoring it clears" {
    # The far end first, so the link resolves and the machine starts clean.
    code=$(create_entity "${TEST_TARGET}" "${CARTRIDGE_TYPE}")
    [ "${code}" = "201" ]
    code=$(create_entity "${TEST_LINKED}" "${LINKED_TYPE}" \
        "$(relationship_json "${CARTRIDGE_REL}" "${TEST_TARGET}")")
    [ "${code}" = "201" ]
    echo "# ${TEST_LINKED} links to ${TEST_TARGET}" >&3

    # Deleting the object leaves the subject untouched -- it still has exactly
    # one relationship -- so this must be reported as a link that no longer
    # resolves, and it must be reported against the entity that still exists.
    code=$(delete_entity "${TEST_TARGET}")
    [ "${code}" = "204" ]
    assert_alert "${TEST_LINKED}" "${CLASS_CONSTRAINT}"

    # Putting the target back has to retract it again. An alert that survives
    # the condition that raised it is the failure this suite is here to catch.
    code=$(create_entity "${TEST_TARGET}" "${CARTRIDGE_TYPE}")
    [ "${code}" = "201" ]
    echo "# restored ${TEST_TARGET}" >&3
    assert_no_alert "${TEST_LINKED}"
}

@test "a node shape on a relationship's object alerts on the owner through scorpio and alerta" {
    # The part has no hasE2ELevel, which the owner's declaration of it requires.
    code=$(create_entity "${TEST_NODE_PART}" "${PART_TYPE}")
    [ "${code}" = "201" ]
    code=$(create_entity "${TEST_NODE_OWNER}" "${OWNER_TYPE}" \
        "$(relationship_json "${PART_REL}" "${TEST_NODE_PART}")")
    [ "${code}" = "201" ]
    echo "# ${TEST_NODE_OWNER} refers to ${TEST_NODE_PART}, which lacks its level" >&3
    assert_alert "${TEST_NODE_OWNER}" "${NODE_CONSTRAINT}"
    # On the owner, never on the part: the part conforms to its own type.
    [ "$(open_alerts_for "${TEST_NODE_PART}")" -eq 0 ]
    alert_texts_for "${TEST_NODE_OWNER}" | grep -F "${TEST_NODE_PART}" | grep -F -q "hasE2ELevel"

    # The level arrives on the PART; nothing about the owner changes.
    code=$(set_property "${TEST_NODE_PART}" "${LEVEL_PROP}" 0.5)
    [ "${code}" = "204" ]
    echo "# gave ${TEST_NODE_PART} its level" >&3
    assert_no_alert "${TEST_NODE_OWNER}" "${NODE_CONSTRAINT}"

    # Deleting the part leaves the owner referring to nothing: required members
    # of a missing entity are missing.
    code=$(delete_entity "${TEST_NODE_PART}")
    [ "${code}" = "204" ]
    echo "# deleted ${TEST_NODE_PART}" >&3
    assert_alert "${TEST_NODE_OWNER}" "${NODE_CONSTRAINT}"
}

@test "a sparql constraint reads the knowledge, and clears when the value becomes valid" {
    # The production KMS carries four sh:sparql constraints and this suite
    # carried none, so no e2e test had ever run one against Flink -- they were
    # exercised offline against the SQLite oracle only. That gap hides a whole
    # class of divergence, because a SPARQL constraint reaches the ontology
    # through the `rdf` table, and in Flink that is join STATE rather than a
    # table that is simply there. State can go away; a table cannot. The oracle
    # cannot tell the difference and will happily keep agreeing with itself.
    #
    # e2e_state_ELSEWHERE is isValidForE2E E2ECartridge, not the focus class,
    # so a machine carrying it violates -- and deciding that requires walking
    # rdfs:subClassOf* through the knowledge rather than reading an attribute.
    code=$(create_entity "${TEST_SPARQL}" "${KNOWLEDGE_TYPE}" \
        "$(iri_property_json "${KNOWN_STATE_PROP}" "${STATE_ELSEWHERE}")")
    [ "${code}" = "201" ]
    echo "# ${TEST_SPARQL} carries a state valid only for another class" >&3
    assert_alert "${TEST_SPARQL}" "${SPARQL_CONSTRAINT}"

    # Swapping in a state that IS valid for this class has to retract it. This
    # half is what fails if the knowledge has gone out of the join: with no rdf
    # rows to match, the constraint answers the same way whatever the value is.
    code=$(set_iri_property "${TEST_SPARQL}" "${KNOWN_STATE_PROP}" "${STATE_GOOD}")
    [ "${code}" = "204" ]
    echo "# swapped it for a state that is valid" >&3
    assert_no_alert "${TEST_SPARQL}" "${SPARQL_CONSTRAINT}"
}

@test "the model instance survives being deployed, deleted and deployed again" {
    # The operator's actual loop, and the one that broke: deploy the model,
    # look at the alerts, delete it, look again -- twice, because a deployment
    # that only works the first time is not a working deployment.
    #
    # Deleting the model used to RAISE alerts rather than clear them. Every
    # entity loses its attributes at the same moment it is deleted, the count
    # of a mandatory property drops to zero, and unless the check can tell
    # "attribute gone" from "entity gone" it reports the missing property on an
    # entity that no longer exists -- permanently, because nothing recomputes a
    # verdict for something Scorpio no longer has. Measured on the kms model:
    # thirteen CountConstraint alerts that never cleared. So the assertion that
    # matters is not that deleting is quiet, but that it is quiet TWICE, with a
    # redeployment in between to prove the alerts still come back.

    echo "# round 1: deploy" >&3
    upsert_model
    assert_model_alerting

    echo "# round 1: delete" >&3
    delete_model
    assert_model_silent

    echo "# round 2: deploy the same model instance again" >&3
    upsert_model
    assert_model_alerting

    echo "# round 2: delete" >&3
    delete_model
    assert_model_silent
}

@test "an entity deleted in scorpio and created again alerts a second time" {
    # A deletion is recorded as a tombstone, and a tombstone that is allowed to
    # outrank everything written after it would suppress the entity for good --
    # silently, because a missing alert looks exactly like a healthy entity.
    # Recreating the same id has to raise the alert again.
    code=$(create_entity "${TEST_RECREATE}" "${MACHINE_TYPE}")
    [ "${code}" = "201" ]
    assert_alert "${TEST_RECREATE}" "${COUNT_CONSTRAINT}"

    code=$(delete_entity "${TEST_RECREATE}")
    [ "${code}" = "204" ]
    assert_no_alert "${TEST_RECREATE}"
    echo "# ${TEST_RECREATE} deleted and its alert closed" >&3

    code=$(create_entity "${TEST_RECREATE}" "${MACHINE_TYPE}")
    [ "${code}" = "201" ]
    echo "# recreated ${TEST_RECREATE} under the same id" >&3
    assert_alert "${TEST_RECREATE}" "${COUNT_CONSTRAINT}"
}

@test "numbers are typed as JSON-LD types them, through scorpio and the bridge" {
    # The scenarios of shacl2flink/literal-datatypes (#958) where only Flink
    # can show them: the debezium bridge writes 80.0 as 80, a declared double
    # included, and passes a type on only for an explicit @type. The silent
    # entities are created first and checked last, after every loud one has
    # alerted, so that "no alert" means "checked and found valid" rather than
    # "not processed yet".
    local name attr value code
    code=$(create_entity "${NUMBER_RELATIONSHIP}" "${NUMBER_TYPE}" \
        "$(relationship_json "${E2E}/hasE2EBareDouble" urn:e2e:iri)")
    [ "${code}" = "201" ]
    for spec in "${NUMBER_SILENT[@]}" "${NUMBER_LOUD[@]}"; do
        IFS='|' read -r name attr value <<< "${spec}"
        code=$(create_entity "urn:e2e-number-${name}:${RUN_ID}" "${NUMBER_TYPE}" \
            "\"${E2E}/${attr}\":{\"type\":\"Property\",\"value\":${value}}")
        [ "${code}" = "201" ] || { echo "# create ${name} -> HTTP ${code}" >&3; return 1; }
    done
    for spec in "${NUMBER_LOUD[@]}"; do
        IFS='|' read -r name attr value <<< "${spec}"
        assert_alert "urn:e2e-number-${name}:${RUN_ID}" "${DATATYPE_CONSTRAINT}"
    done
    for spec in "${NUMBER_SILENT[@]}"; do
        IFS='|' read -r name attr value <<< "${spec}"
        assert_no_alert "urn:e2e-number-${name}:${RUN_ID}" "${DATATYPE_CONSTRAINT}"
    done
    assert_no_alert "${NUMBER_RELATIONSHIP}" "${DATATYPE_CONSTRAINT}"
    assert_no_alert "${NUMBER_RELATIONSHIP}" "${NODEKIND_CONSTRAINT}"
}

# The event of a BARE_CASES component on an attribute: Component[index] names one instance,
# Component alone the alert of a connective.
bare_event() {
    local component=$1 attr=$2
    case "${component}" in
        *\[*) echo "${component%%\[*}(${E2E}/${attr}[${component#*\[})" ;;
        *) echo "${component}(${E2E}/${attr})" ;;
    esac
}

@test "a datatype without sh:nodeKind is judged per instance, beside and inside connectives" {
    # Scorpio passes all of these values on unchanged. Each entity carries many attributes, so
    # several verdicts cost one creation; the silent ones are checked last, as above.
    local entity members ent attr value loud silent component code
    for entity in a b c d; do
        members=""
        for spec in "${BARE_CASES[@]}"; do
            IFS='|' read -r ent attr value loud silent <<< "${spec}"
            [ "${ent}" = "${entity}" ] || continue
            members="${members:+${members},}\"${E2E}/${attr}\":${value}"
        done
        code=$(create_entity "urn:e2e-bare-${entity}:${RUN_ID}" "${DATATYPE_TYPE}" "${members}")
        [ "${code}" = "201" ] || { echo "# create ${entity} -> HTTP ${code}" >&3; return 1; }
    done
    for spec in "${BARE_CASES[@]}"; do
        IFS='|' read -r ent attr value loud silent <<< "${spec}"
        for component in ${loud}; do
            assert_alert "urn:e2e-bare-${ent}:${RUN_ID}" "$(bare_event "${component}" "${attr}")"
        done
    done
    for spec in "${BARE_CASES[@]}"; do
        IFS='|' read -r ent attr value loud silent <<< "${spec}"
        for component in ${silent}; do
            assert_no_alert "urn:e2e-bare-${ent}:${RUN_ID}" "$(bare_event "${component}" "${attr}")"
        done
    done
}

@test "sparql constraints of every supported kind answer as SPARQL does, through scorpio and the bridge" {
    # shacl2flink/sparql-expressions (#1107). All entities first, then the
    # alerts, then the silence: by then each shape has been seen to fire.
    local name fires attributes shape code
    for spec in "${QUERY_CASES[@]}"; do
        IFS='|' read -r name fires attributes <<< "${spec}"
        code=$(create_entity "urn:e2e-query-${name}:${RUN_ID}" "${QUERY_TYPE}" "${attributes}")
        [ "${code}" = "201" ] || { echo "# create ${name} -> HTTP ${code}" >&3; return 1; }
    done
    for spec in "${QUERY_CASES[@]}"; do
        IFS='|' read -r name fires attributes <<< "${spec}"
        for shape in ${fires}; do
            assert_alert "urn:e2e-query-${name}:${RUN_ID}" "${SPARQL_CONSTRAINT}(E2EQuery${shape}Shape)"
        done
    done
    for spec in "${QUERY_CASES[@]}"; do
        IFS='|' read -r name fires attributes <<< "${spec}"
        for shape in ${QUERY_SHAPES}; do
            [[ " ${fires} " == *" ${shape} "* ]] || \
                assert_no_alert "urn:e2e-query-${name}:${RUN_ID}" "${SPARQL_CONSTRAINT}(E2EQuery${shape}Shape)"
        done
    done
    # Every character of the text, as SPARQL builds it, and nothing around it:
    # the message gets the lexical form of ?text, not the quotes of its term.
    local text
    for spec in "${QUERY_MESSAGES[@]}"; do
        IFS='|' read -r name text <<< "${spec}"
        alert_texts_for "urn:e2e-query-${name}:${RUN_ID}" \
            | grep -F -x -q "${SPARQL_CONSTRAINT}(E2EQueryMessageShape): ${text}" || {
            echo "# no alert text \"${text}\" on ${name}; open now:" >&3
            alert_texts_for "urn:e2e-query-${name}:${RUN_ID}" | sed 's/^/#   /' >&3
            return 1
        }
    done
}

@test "a sparql constraint on a target class the knowledge does not declare raises its alert, through scorpio and the bridge" {
    # shacl2flink/sparql-expressions (#1144): before, such entities stayed ok
    # forever, as the constraint found none of them.
    local code
    code=$(create_entity "urn:e2e-undeclared-high:${RUN_ID}" "${UNDECLARED_TYPE}" \
        "\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":20}")
    [ "${code}" = "201" ] || { echo "# create high -> HTTP ${code}" >&3; return 1; }
    code=$(create_entity "urn:e2e-undeclared-low:${RUN_ID}" "${UNDECLARED_TYPE}" \
        "\"${E2E}/hasE2ELower\":{\"type\":\"Property\",\"value\":5}")
    [ "${code}" = "201" ] || { echo "# create low -> HTTP ${code}" >&3; return 1; }
    assert_alert "urn:e2e-undeclared-high:${RUN_ID}" "${SPARQL_CONSTRAINT}(E2EUndeclaredShape)"
    assert_no_alert "urn:e2e-undeclared-low:${RUN_ID}" "${SPARQL_CONSTRAINT}(E2EUndeclaredShape)"
}

@test "sh:hasValue compares numbers, strings and booleans as specified, through scorpio and the bridge" {
    # The sh:hasValue scenarios of shacl2flink/literal-datatypes (#965, #1044,
    # #1045) where only Flink can show them: the bridge writes a plain 80.0 as
    # 80 and passes no type on for a plain number or boolean, so comparing
    # texts alerted on Flink where SQLite did not, and a string constant met a
    # plain number on one side only. Every entity is created first; then every attribute that
    # must alert is waited for, and only after that the ones that must not are
    # checked, so that "no alert" means "checked and found equal" rather than
    # "not processed yet".
    local name value loud silent attr members code
    for spec in "${HASVALUE_CASES[@]}"; do
        IFS='|' read -r name value loud silent <<< "${spec}"
        members=""
        for attr in ${loud} ${silent}; do
            members="${members:+${members},}\"${E2E}/${attr}\":{\"type\":\"Property\",\"value\":${value}}"
        done
        code=$(create_entity "urn:e2e-hasvalue-${name}:${RUN_ID}" "${HASVALUE_TYPE}" "${members}")
        [ "${code}" = "201" ] || { echo "# create ${name} -> HTTP ${code}" >&3; return 1; }
    done
    for spec in "${HASVALUE_CASES[@]}"; do
        IFS='|' read -r name value loud silent <<< "${spec}"
        for attr in ${loud}; do
            assert_alert "urn:e2e-hasvalue-${name}:${RUN_ID}" "${HASVALUE_CONSTRAINT}(${E2E}/${attr})"
        done
    done
    for spec in "${HASVALUE_CASES[@]}"; do
        IFS='|' read -r name value loud silent <<< "${spec}"
        for attr in ${silent}; do
            assert_no_alert "urn:e2e-hasvalue-${name}:${RUN_ID}" "${HASVALUE_CONSTRAINT}(${E2E}/${attr})"
        done
    done
}

@test "a SPARQL aggregate counts only the versions within its horizon, through scorpio and the bridge" {
    # The aggregate time horizon (#1263) on a real Flink, with the readings
    # going through Scorpio and the debezium bridge, which carries the
    # NGSI-LD observedAt into the attribute record. The horizon (PT1H on the
    # rule) is anchored on the newest observedAt of the attribute instance,
    # not on the wall clock, so the observedAt values set here decide which
    # versions count, whenever the test runs. They lie in the past, as
    # historical observations do.
    local t0 t1 t2 code
    t0=$(observed_at $((RUN_ID - 6 * 3600)))
    t1=$(observed_at $((RUN_ID - 6 * 3600 + 1800)))
    t2=$(observed_at $((RUN_ID - 6 * 3600 + 1800 + 3 * 3600)))

    # Two readings half an hour apart: both within the hour, the count is 2.
    code=$(create_entity "${TEST_HORIZON}" "${HORIZON_TYPE}" \
        "$(observed_property_json "${READING_PROP}" 1 "${t0}")")
    [ "${code}" = "201" ]
    code=$(set_observed_property "${TEST_HORIZON}" "${READING_PROP}" 2 "${t1}")
    [ "${code}" = "204" ]
    echo "# ${TEST_HORIZON}: readings observed at ${t0} and ${t1}" >&3
    assert_alert "${TEST_HORIZON}" "${MAXINCLUSIVE_CONSTRAINT}(${READING_COUNT_PROP}" || {
        echo "# hasE2EReadingCount in scorpio: $(property_value "${TEST_HORIZON}" "${READING_COUNT_PROP}")" >&3
        return 1
    }
    # A count is a number: the text names the bound, it is not "not comparable" (#1266).
    local text
    text=$(alert_texts_for "${TEST_HORIZON}" | grep -F "${MAXINCLUSIVE_CONSTRAINT}(${READING_COUNT_PROP}")
    echo "# ${text}" >&3
    echo "${text}" | grep -E -q 'is not <= 1(\.0)?\.$'
    if echo "${text}" | grep -F -q 'not comparable'; then return 1; fi

    # A third reading three hours later moves the anchor: the two before it
    # are older than its hour, leave the window and are counted out. The
    # count drops to 1 (without the horizon it would be 3), and the alert
    # clears.
    code=$(set_observed_property "${TEST_HORIZON}" "${READING_PROP}" 3 "${t2}")
    [ "${code}" = "204" ]
    echo "# a third reading observed at ${t2}" >&3
    assert_no_alert "${TEST_HORIZON}" "${MAXINCLUSIVE_CONSTRAINT}(${READING_COUNT_PROP}" || {
        echo "# hasE2EReadingCount in scorpio: $(property_value "${TEST_HORIZON}" "${READING_COUNT_PROP}")" >&3
        return 1
    }
}

@test "a FILTER NOT EXISTS inside an aggregating rule reads the history, through scorpio and the bridge" {
    # #1267: the subquery of a FILTER NOT EXISTS in a rule with GROUP BY read
    # an unreplaced table and failed in Flink. E2EReadingsUnlikeTheReferenceShape
    # counts the readings, with their history, that no reference has: with
    # the reference 7 and the readings 5 and 7, it is 1 (2 without the filter).
    # Both methods compile it.
    local t0 t1 code waited=0 value
    t0=$(observed_at $((RUN_ID - 1800)))
    t1=$(observed_at $((RUN_ID - 900)))
    code=$(create_entity "${TEST_EXISTS}" "${EXISTS_TYPE}" \
        "$(observed_property_json "${EXISTS_REFERENCE_PROP}" 7 "${t0}"),$(observed_property_json "${EXISTS_READING_PROP}" 5 "${t0}")")
    [ "${code}" = "201" ] || { echo "# create -> HTTP ${code}" >&3; return 1; }
    code=$(set_observed_property "${TEST_EXISTS}" "${EXISTS_READING_PROP}" 7 "${t1}")
    [ "${code}" = "204" ] || { echo "# reading 7 -> HTTP ${code}" >&3; return 1; }
    while [ "${waited}" -lt "${TIMEOUT}" ]; do
        value=$(property_value "${TEST_EXISTS}" "${EXISTS_COUNT_PROP}")
        echo "${value}" | grep -E -q '^1(\.0)?$' && return 0
        sleep "${POLL}"
        waited=$((waited + POLL))
    done
    echo "# hasE2EExistsCount in scorpio after ${TIMEOUT}s: ${value}" >&3
    return 1
}

@test "the EURange rule reads the JSON range of a sub-attribute and lists every attribute out of range, through scorpio and the bridge" {
    # shacl2flink/sparql-expressions (gh-1300): a sub-attribute, its JSON
    # payload read with ifn:jsonNumber, the text of a number, and the alert
    # text listing every solution, sorted. The same rule gives the same
    # verdicts in SQLite and pySHACL (sql-cases/sparql-subattributes-json,
    # kms-constraints/test39): "Three engines".
    local out="urn:e2e-eurange-out:${RUN_ID}" inside="urn:e2e-eurange-in:${RUN_ID}" code
    code=$(create_entity "${out}" "${EURANGE_TYPE}" \
        "$(eurange_json hasE2ETemperature 500 '{"xsd:Low":0.0,"xsd:High":400.0}'),$(eurange_json hasE2EPressure 12 '{"xsd:High":10}')")
    [ "${code}" = "201" ] || { echo "# create out -> HTTP ${code}" >&3; return 1; }
    # On the bound of its range, a text, Low above High and an empty range: no verdict.
    code=$(create_entity "${inside}" "${EURANGE_TYPE}" \
        "$(eurange_json hasE2ETemperature 400 '{"xsd:Low":0.0,"xsd:High":400.0}'),$(eurange_json hasE2EPressure '"high"' '{"xsd:High":10}'),$(eurange_json hasE2ELevel 5 '{"xsd:Low":10,"xsd:High":1}'),$(eurange_json hasE2EFlow 3 '{}')")
    [ "${code}" = "201" ] || { echo "# create in -> HTTP ${code}" >&3; return 1; }
    assert_alert "${out}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)"
    local text="${E2E}/hasE2EPressure not in [-INF, 10.0]; ${E2E}/hasE2ETemperature not in [0.0, 400.0]"
    alert_texts_for "${out}" | grep -F -x -q "${SPARQL_CONSTRAINT}(E2EEURangeShape): ${text}" || {
        echo "# no alert text \"${text}\"; open now:" >&3
        alert_texts_for "${out}" | sed 's/^/#   /' >&3
        return 1
    }
    assert_no_alert "${inside}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)"
    # A new value still out of range (opcua/rulesets): the text names no value,
    # so it stays as it is, and the alert stays open.
    code=$(set_eurange_value "${out}" hasE2ETemperature 450 '{"xsd:Low":0.0,"xsd:High":400.0}')
    [ "${code}" = "204" ] || { echo "# update to 450 -> HTTP ${code}" >&3; return 1; }
    sleep $((POLL * 4))
    alert_texts_for "${out}" | grep -F -x -q "${SPARQL_CONSTRAINT}(E2EEURangeShape): ${text}" || {
        echo "# the text changed with the value; open now:" >&3
        alert_texts_for "${out}" | sed 's/^/#   /' >&3
        return 1
    }
    # Back in range: the alert is cleared.
    code=$(set_eurange_value "${out}" hasE2ETemperature 300 '{"xsd:Low":0.0,"xsd:High":400.0}')
    [ "${code}" = "204" ] || { echo "# update to 300 -> HTTP ${code}" >&3; return 1; }
    code=$(set_eurange_value "${out}" hasE2EPressure 5 '{"xsd:High":10}')
    [ "${code}" = "204" ] || { echo "# update to 5 -> HTTP ${code}" >&3; return 1; }
    assert_no_alert "${out}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)"
}

@test "the EURange rule judges the attributes of an entity of any type at any depth, a variable of a variable too, through scorpio and the bridge" {
    # shacl2flink/sparql-expressions, "An attribute may be the focus node of
    # a SPARQL constraint" (gh-1300): E2EEURangeShape has the target
    # sh:targetSubjectsOf opcua:hasEURange. The entity's type is targeted by
    # no shape; hasE2ELevel (depth 1) and hasE2EPressure, a sub-attribute of
    # hasE2ETemperature (depth 2), are out of range and listed in one text;
    # hasE2ETemperature is in range, and hasE2EFlow is above any range but
    # carries none, so it is no focus node.
    local id="urn:e2e-eurange-device:${RUN_ID}" code
    local pressure_out pressure_in
    pressure_out=$(eurange_json hasE2EPressure 12 '{"xsd:High":10}')
    pressure_in=$(eurange_json hasE2EPressure 5 '{"xsd:High":10}')
    code=$(create_entity "${id}" "${EURANGE_DEVICE_TYPE}" \
        "$(eurange_json hasE2ETemperature 5 '{"xsd:Low":0.0,"xsd:High":400.0}' "${pressure_out}"),$(eurange_json hasE2ELevel 50 '{"xsd:Low":0,"xsd:High":10}'),\"${E2E}/hasE2EFlow\":{\"type\":\"Property\",\"value\":9000}")
    [ "${code}" = "201" ] || { echo "# create -> HTTP ${code}" >&3; return 1; }
    assert_alert_text "${id}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)" \
        "${E2E}/hasE2ELevel not in [0.0, 10.0]; ${E2E}/hasE2EPressure not in [-INF, 10.0]"
    # The variable of a variable back in range: only hasE2ELevel is listed.
    code=$(set_eurange_value "${id}" hasE2ETemperature 5 '{"xsd:Low":0.0,"xsd:High":400.0}' "${pressure_in}")
    [ "${code}" = "204" ] || { echo "# update hasE2EPressure to 5 -> HTTP ${code}" >&3; return 1; }
    assert_alert_text "${id}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)" "${E2E}/hasE2ELevel not in [0.0, 10.0]"
    # The ranges removed while the alert is raised: posting a value alone replaces the attribute instance
    # and drops its sub-attributes. hasE2ELevel stays at 50, but no attribute of the entity carries an
    # EURange any more: the entity has no focus node and leaves the rule's entities, so its row is
    # retracted and the alert cleared, as when an entity leaves a target class.
    code=$(set_property "${id}" "${E2E}/hasE2ETemperature" 5)
    [ "${code}" = "204" ] || { echo "# replace hasE2ETemperature -> HTTP ${code}" >&3; return 1; }
    code=$(set_property "${id}" "${E2E}/hasE2ELevel" 50)
    [ "${code}" = "204" ] || { echo "# replace hasE2ELevel -> HTTP ${code}" >&3; return 1; }
    assert_no_alert "${id}" "${SPARQL_CONSTRAINT}(E2EEURangeShape)"
}

@test "a deactivated rule constructs nothing, through scorpio and the bridge" {
    # shacl2flink/sparql-expressions, "A deactivated rule" (gh-1300), with
    # either method: E2EDeactivatedRuleShape, and E2EDeactivatedRuleOfShape
    # whose rule is deactivated (gh-1319), would write hasE2EFromRule, which
    # E2EListMachineShape forbids. E2EQueryListConstantShape alerts on the same
    # entity, which shows that the entity was judged.
    local id="urn:e2e-deactivated-rule:${RUN_ID}" code
    code=$(create_entity "${id}" "${LIST_TYPE}" "\"${E2E}/hasE2EHotA\":{\"type\":\"Property\",\"value\":150}")
    [ "${code}" = "201" ] || { echo "# create -> HTTP ${code}" >&3; return 1; }
    assert_alert "${id}" "${SPARQL_CONSTRAINT}(E2EQueryListConstantShape)"
    sleep 30
    assert_no_alert "${id}" "${COUNT_CONSTRAINT}(${E2E}/hasE2EFromRule"
    assert_no_alert "${id}" "E2EDeactivated"
    [ "$(property_value "${id}" "${E2E}/hasE2EFromRule")" = "none" ] || {
        echo "# hasE2EFromRule in scorpio: $(property_value "${id}" "${E2E}/hasE2EFromRule")" >&3
        return 1
    }
}
