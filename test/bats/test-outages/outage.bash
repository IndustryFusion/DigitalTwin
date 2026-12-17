# Copyright (c) 2026 IndustryFusion Foundation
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
# What the outage suites share: to stop a part of the platform for real, to
# bring it back, and to wait with a limit that says what is missing.
#
# Kafka's tools run in a pod of their own and the database is asked in its own
# pod, not through kubefwd, which has to find a replaced pod first.

# shellcheck disable=SC2034 # used by the suites
NAMESPACE=iff
TOOLS=outage-kafka-tools
DATABASE=acid-cluster
SCORPIO=scorpio-all-in-one-runner
BRIDGES=(mqtt-bridge debezium-bridge ngsild-updates-bridge timescaledb-bridge alerta-bridge)
CHANGES_TOPIC=iff.ngsild.public.entity
ATTRIBUTES_TOPIC=iff.ngsild.attributes
UPDATES_TOPIC=iff.ngsild-updates
KEYCLOAK_URL=http://keycloak.local/auth/realms
NGSILD_URL=http://ngsild.local/ngsi-ld/v1/entities
ALERTA_URL=http://alerta.local
WATCHDOG_JOB=platform-watchdog-outage

k() { kubectl -n "${NAMESPACE}" "$@"; }

# wait_until <seconds> <what is awaited> <command>...: until the command
# succeeds. At the end of the time it says what is missing and what the
# command printed last.
wait_until() {
    local limit=$1 what=$2 start out
    shift 2
    start=$(date +%s)
    while true; do
        if out=$("$@" 2>&1); then
            echo "after $(( $(date +%s) - start )) s: ${what}"
            return 0
        fi
        if [ $(( $(date +%s) - start )) -ge "${limit}" ]; then
            echo "not within ${limit} s: ${what}"
            echo "last answer: ${out}"
            return 1
        fi
        sleep 3
    done
}

# --- Kafka ---------------------------------------------------------------

start_tools() {
    local image
    image=$(k get pods -l strimzi.io/cluster=my-cluster,strimzi.io/kind=Kafka,strimzi.io/name=my-cluster-kafka -o jsonpath='{.items[0].spec.containers[0].image}')
    k delete pod "${TOOLS}" --ignore-not-found
    k run "${TOOLS}" --image="${image}" --restart=Never --command -- sleep 14400
    k wait --for=condition=ready "pod/${TOOLS}" --timeout=180s
}

# kafka <tool> <arguments>...: a Kafka tool, stdin passed on
kafka() {
    local tool=$1
    shift
    k exec -i "${TOOLS}" -- env KAFKA_HEAP_OPTS=-Xmx128M timeout 120 "/opt/kafka/bin/${tool}" \
        --bootstrap-server my-cluster-kafka-bootstrap:9092 "$@"
}

# produce <topic>: lines "<key>|<value>" from stdin
produce() {
    kafka kafka-console-producer.sh --topic "$1" --property parse.key=true --property 'key.separator=|'
}

# topic_end <topic>: the offset after its last record. The topics have one partition.
topic_end() {
    kafka kafka-get-offsets.sh --topic "$1" | awk -F: '$2 == 0 {print $3}' | grep .
}

# records_since <topic> <offset>: the values from there to the end, in order
records_since() {
    local end
    end=$(topic_end "$1") || return 1
    [ "${end}" -gt "$2" ] || return 0
    kafka kafka-console-consumer.sh --topic "$1" --partition 0 --offset "$2" \
        --max-messages $(( end - $2 )) --timeout-ms 30000 2>/dev/null
}

has_grown_by() { # <topic> <offset> <records>
    local end
    end=$(topic_end "$1") || return 1
    echo "$(( end - $2 )) of $3 records in $1"
    [ $(( end - $2 )) -ge "$3" ]
}

kafka_pods() { k get pods -l strimzi.io/cluster=my-cluster,strimzi.io/name=my-cluster-kafka -o name; }
kafka_answers() { topic_end "${ATTRIBUTES_TOPIC}" >/dev/null; }

# The operator first, or it would bring the broker back at once.
stop_kafka() {
    k scale deployment strimzi-cluster-operator --replicas=0
    wait_until 120 "the Kafka operator is gone" no_pods -l name=strimzi-cluster-operator
    k delete pod -l strimzi.io/cluster=my-cluster,strimzi.io/name=my-cluster-kafka --now --timeout=120s
    [ -z "$(kafka_pods)" ]
    echo "Kafka stopped at $(date +%T)"
}

start_kafka() {
    k scale deployment strimzi-cluster-operator --replicas=1
    wait_until 420 "Kafka answers" kafka_answers
}

# --- Scorpio and the database --------------------------------------------

no_pods() { [ -z "$(k get pods "$@" -o name)" ]; }

deployment_ready() {
    local state
    state=$(k get deployment "$1" -o jsonpath='{.spec.replicas} {.status.readyReplicas} {.status.updatedReplicas}')
    echo "$1: ${state}"
    [[ "${state}" =~ ^([1-9][0-9]*)\ ([0-9]+)\ ([0-9]+)$ ]] && [ "${BASH_REMATCH[1]}" = "${BASH_REMATCH[2]}" ] && [ "${BASH_REMATCH[1]}" = "${BASH_REMATCH[3]}" ]
}

stop_deployment() { # <deployment> <label selector of its pods>
    k scale deployment "$1" --replicas=0
    wait_until 180 "$1 is gone" no_pods -l "$2"
}

start_deployment() { # <deployment> <seconds>
    k scale deployment "$1" --replicas=1
    wait_until "$2" "$1 is ready" deployment_ready "$1"
}

sql() { k exec "${DATABASE}-0" -c postgres -- psql -U postgres -d tsdb -v ON_ERROR_STOP=1 -Atc "$1"; }
database_answers() { [ "$(sql 'SELECT NOT pg_is_in_recovery()')" = t ]; }

stop_database() {
    k scale deployment postgres-operator --replicas=0
    wait_until 120 "the Postgres operator is gone" no_pods -l app.kubernetes.io/name=postgres-operator
    k scale statefulset "${DATABASE}" --replicas=0
    wait_until 180 "the database is gone" no_pods -l "cluster-name=${DATABASE}"
    echo "database stopped at $(date +%T)"
}

start_database() {
    k scale statefulset "${DATABASE}" --replicas=1
    k scale deployment postgres-operator --replicas=1
    wait_until 420 "the database answers" database_answers
}

# --- tokens, entities, the watchdog --------------------------------------

user_password() { k get secret/credential-iff-realm-user-iff -o jsonpath='{.data.password}' | base64 -d; }

user_token() {
    curl -sf --max-time 20 "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" -d client_id=scorpio \
        -d grant_type=password -d username=realm_user --data-urlencode "password=$(user_password)" | jq -er .access_token
}

# device_token <device> <gateway>: what a device gets when it is onboarded
device_token() {
    local url="${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" tokens
    tokens=$(curl -sf --max-time 20 "${url}" -d client_id=device -d grant_type=password -d username=realm_user \
        --data-urlencode "password=$(user_password)")
    curl -sf --max-time 20 "${url}" -d client_id=device -d grant_type=refresh_token \
        -d "refresh_token=$(jq -r .refresh_token <<<"${tokens}")" -d "orig_token=$(jq -r .access_token <<<"${tokens}")" \
        -H "X-DeviceID: $1" -H "X-GatewayID: $2" | jq -er .access_token
}

# ngsild <method> <path below entities> [<body>]: prints the HTTP status
ngsild() {
    local body=()
    [ -z "${3:-}" ] || body=(-d "$3")
    curl -s --max-time 30 -o /dev/null -w '%{http_code}' -X "$1" "${NGSILD_URL}$2" \
        -H "Authorization: Bearer $(user_token)" -H 'Content-Type: application/json' "${body[@]}" || true
}

scorpio_answers() {
    local status
    status=$(ngsild GET "/urn:outage:nobody")
    echo "Scorpio: ${status}"
    [ "${status}" = 404 ]
}

suspend_watchdog() {
    k patch cronjob platform-watchdog -p "{\"spec\":{\"suspend\":$1}}"
}

# bridge_alert <part of the log line>: one run of the watchdog says this
bridge_alert() {
    k delete job "${WATCHDOG_JOB}" --ignore-not-found >/dev/null
    k create job "${WATCHDOG_JOB}" --from=cronjob/platform-watchdog >/dev/null
    k wait --for=condition=complete "job/${WATCHDOG_JOB}" --timeout=240s >/dev/null
    k logs "job/${WATCHDOG_JOB}" | grep "/BridgeHealth"
    k logs "job/${WATCHDOG_JOB}" | grep -qF "$1"
}

# --- after each test -----------------------------------------------------

connectors_run() {
    local states
    states=$(k get kafkaconnectors -o json | jq -r '.items[] | .metadata.name + " " + ([.status.connectorStatus.connector.state // "UNKNOWN"] + [.status.connectorStatus.tasks[]?.state] | join(" "))')
    echo "${states}"
    [ -n "${states}" ] && ! grep -vE '^[^ ]+( RUNNING){2,}$' <<<"${states}"
}

# The whole platform answers again. Each test starts from there, so that it
# doesn't fail for what an earlier one left behind.
platform_answers() {
    local bridge missing=0
    wait_until 420 "Kafka answers" kafka_answers || missing=1
    wait_until 420 "the database answers" database_answers || missing=1
    wait_until 420 "Scorpio and Keycloak answer" scorpio_answers || missing=1
    for bridge in "${BRIDGES[@]}"; do
        # after some failed starts Kubernetes waits 5 minutes before the next one
        wait_until 420 "${bridge} is ready" deployment_ready "${bridge}" || missing=1
    done
    connectors_recover || missing=1
    bash "${BATS_TEST_DIRNAME}/../../wait-for-flink-jobs.sh" 600 || missing=1
    return "${missing}"
}

# An outage of the database ends the connectors' tasks, and Kafka Connect leaves
# them so. With a validation deployed, the platform's restarter repairs that
# within minutes; without one, as here, only after half an hour (#1516).
restart_failed_connectors() {
    k get kafkaconnectors -o json | jq -e '[.items[].status.connectorStatus | .connector.state, .tasks[]?.state] | index("FAILED")' >/dev/null || return 0
    echo "a connector has failed, Kafka Connect restarts"
    k delete pod -l app.kubernetes.io/instance=kafka-connect --timeout=180s
}

connectors_recover() {
    # Strimzi reads their state every two minutes
    wait_until 180 "the Debezium connectors run" connectors_run && return 0
    restart_failed_connectors
    wait_until 600 "the Debezium connectors run" connectors_run
}

# Starts whatever a test has stopped. Nothing happens to what runs.
start_everything() {
    local d
    k scale statefulset "${DATABASE}" --replicas=1
    for d in postgres-operator strimzi-cluster-operator "${SCORPIO}" "${BRIDGES[@]}"; do
        k scale deployment "${d}" --replicas=1
    done
}

outage_setup_file() {
    start_tools
    suspend_watchdog true
    platform_answers
}

outage_teardown_file() {
    k delete job "${WATCHDOG_JOB}" --ignore-not-found
    k delete pod "${TOOLS}" --ignore-not-found --wait=false
    suspend_watchdog false
}

outage_teardown() {
    start_everything
    platform_answers
}
