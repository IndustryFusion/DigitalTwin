#!/usr/bin/env bats
#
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
# The platform watchdog as deployed: one run of its CronJob on the installed
# platform judges the validation state from the Connect log and Flink, reads
# the KafkaConnectors, keeps its findings in its ConfigMap and posts to
# Alerta. A freshly installed platform is consistent or still rebuilding,
# never inconsistent. The scenarios themselves are in test/bats-unit.
#
# With VALIDATION_DEPLOYED=true (shacl2flink's test-flink-e2e runs it while its
# validation is deployed) the statementset must exist, and the watchdog must
# have read the reset from Flink and found a complete refresh of both
# connectors; without it the test follows what the platform has.

DEBUG=${DEBUG:-false}
VALIDATION_DEPLOYED=${VALIDATION_DEPLOYED:-false}
SKIP=
NAMESPACE=iff
ALERTA_URL=http://alerta.local
JOB=platform-watchdog-e2e
LOOP=watchdog-loop-e2e
STALL=watchdog-stall-e2e
TOOLS=watchdog-e2e-kafka-tools

get_alerta_api_key() {
    kubectl -n "${NAMESPACE}" get secret alerta -o jsonpath='{.data.alerta-admin-key}' | base64 -d
}

# alerts <query>: Alerta's answer, closed alerts included
alerts() {
    curl -s -H "Authorization: Key $(get_alerta_api_key)" "${ALERTA_URL}/api/alerts?$1"
}

# start_kafka_tools: a pod for them, with the image the watchdog uses. Not in
# the broker's pod: Java tools beside a small broker can cost it its memory.
start_kafka_tools() {
    local image
    image=$(kubectl -n "${NAMESPACE}" get cronjob platform-watchdog -o jsonpath='{.spec.jobTemplate.spec.template.spec.initContainers[0].image}')
    kubectl -n "${NAMESPACE}" run "${TOOLS}" --image="${image}" --restart=Never --command -- sleep 3600
    kubectl -n "${NAMESPACE}" wait --for=condition=ready "pod/${TOOLS}" --timeout=180s
}

# kafka <tool> <arguments>...: a Kafka tool in that pod, stdin passed on
kafka() {
    local tool="$1"
    shift
    kubectl -n "${NAMESPACE}" exec -i "${TOOLS}" -- \
        env KAFKA_HEAP_OPTS=-Xmx64M "/opt/kafka/bin/${tool}" --bootstrap-server my-cluster-kafka-bootstrap:9092 "$@"
}

# The scheduled runs are suspended while the test runs its own: two runs at
# once would patch the watchdog's ConfigMap over each other.
setup_file() {
    kubectl -n "${NAMESPACE}" patch cronjob platform-watchdog -p '{"spec":{"suspend":true}}'
    for _ in $(seq 1 90); do
        [ -z "$(kubectl -n "${NAMESPACE}" get cronjob platform-watchdog -o jsonpath='{.status.active}')" ] && break
        sleep 2
    done
    # the test of a stalled source lets the watchdog judge another job
    kubectl -n "${NAMESPACE}" get configmap platform-watchdog-state -o json | jq -c '{data: (.data // {})}' > "${BATS_FILE_TMPDIR}/state.json"
}

teardown_file() {
    kubectl -n "${NAMESPACE}" delete job "${JOB}" --ignore-not-found
    kubectl -n "${NAMESPACE}" delete beamsqlstatementset "${LOOP}" "${STALL}" --ignore-not-found --timeout=120s
    kubectl -n "${NAMESPACE}" delete beamsqltable "${LOOP}" "${STALL}-in" "${STALL}-out" --ignore-not-found
    if [ "${VALIDATION_DEPLOYED}" != true ]; then
        kafka kafka-configs.sh --alter --entity-type clients --entity-name "${STALL}" --delete-config producer_byte_rate || true
        kafka kafka-topics.sh --delete --if-exists --topic "${STALL}-.*" || true
        kubectl -n "${NAMESPACE}" delete pod "${TOOLS}" --ignore-not-found --wait=false
    fi
    kubectl -n "${NAMESPACE}" patch configmap platform-watchdog-state --type json \
        -p "$(jq -c '[{op: "replace", path: "/data", value: .data}]' "${BATS_FILE_TMPDIR}/state.json")"
    for resource in "${LOOP}" "${STALL}" no-core-services; do alerts "resource=${resource}"; done | jq -r '.alerts[].id' | while read -r id; do
        curl -s -X DELETE -H "Authorization: Key $(get_alerta_api_key)" "${ALERTA_URL}/api/alert/${id}"
    done
    kubectl -n "${NAMESPACE}" patch cronjob platform-watchdog -p '{"spec":{"suspend":false}}'
}

# run_watchdog [<name>=<value>...]: one run, with these variables changed
run_watchdog() {
    local changes='{}' v
    for v in "$@"; do changes=$(jq -c --arg k "${v%%=*}" --arg v "${v#*=}" '.[$k] = $v' <<<"${changes}"); done
    kubectl -n "${NAMESPACE}" delete job "${JOB}" --ignore-not-found
    kubectl -n "${NAMESPACE}" create job "${JOB}" --from=cronjob/platform-watchdog --dry-run=client -o json \
        | jq --argjson c "${changes}" '.spec.template.spec.containers[0].env |=
            (map(select(.name as $n | $c | has($n) | not)) + ($c | to_entries | map({name: .key, value: .value})))' \
        | kubectl -n "${NAMESPACE}" create -f -
    kubectl -n "${NAMESPACE}" wait --for=condition=complete "job/${JOB}" --timeout=300s
}

@test "the platform watchdog judges the validation state and the connectors of the installed platform" {
    $SKIP
    run_watchdog
    run kubectl -n "${NAMESPACE}" logs "job/${JOB}"
    echo "${output}"
    [[ "${output}" =~ \[(normal|warning)\]\ shacl-validation/ValidationConsistency ]]
    [[ "${output}" != *"[critical] shacl-validation/ValidationConsistency"* ]]
    [[ "${output}" == *"entity-table-connector/ConnectorState: "* ]]
    [[ "${output}" == *"rdf-table-connector/ConnectorState: "* ]]
    # the Connect pods of the installed platform run, and the replaced check's alert is closed
    [[ "${output}" == *"[normal] kafka-connect/ConnectPods: running"* || "${output}" == *"[normal] kafka-connect/ConnectPods: starting"* ]]
    [[ "${output}" == *"[normal] kafka-connect/ResyncRecency: replaced"* ]]
    # Core Services runs, and what its sources read can be assessed
    [[ "${output}" == *"[normal] core-services-job/CoreServicesState: RUNNING"* ]]
    [[ "${output}" == *"[normal] core-services-job/SourceProgress: reading"* ]]
    observing=$(kubectl -n "${NAMESPACE}" get configmap platform-watchdog-state -o jsonpath='{.data.observing_since}')
    [ -n "${observing}" ]
    if [ "${VALIDATION_DEPLOYED}" = true ] || kubectl -n "${NAMESPACE}" get beamsqlstatementsets shacl-validation >/dev/null 2>&1; then
        kubectl -n "${NAMESPACE}" get beamsqlstatementsets shacl-validation
        # With the validation deployed, the watchdog read the reset from
        # Flink (a wrong Flink host or JobManager selector leaves it unset),
        # and the Connect log of the installed platform holds a complete
        # snapshot of both connectors, so it found one of each: this fails
        # when the Debezium log lines or their connector context change.
        state=$(kubectl -n "${NAMESPACE}" get configmap platform-watchdog-state -o json)
        jq -e '.data.reset | tonumber > 0' <<<"${state}"
        [[ "${output}" != *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
        # The refreshes must come from the log of the running Connect pod,
        # which snapshots both connectors when it starts: keys an earlier
        # pod's log left in the state don't count. A pod restarted just
        # before has its snapshot still running, so the watchdog runs again.
        connect_start=$(kubectl -n "${NAMESPACE}" get pods -l app.kubernetes.io/instance=kafka-connect \
            -o jsonpath='{.items[0].status.containerStatuses[0].state.running.startedAt}')
        since=$(date -u -d "${connect_start}" +%s)
        for _ in $(seq 1 10); do
            state=$(kubectl -n "${NAMESPACE}" get configmap platform-watchdog-state -o json)
            jq -e --argjson since "${since}" \
                '.data | ((."entity-table-connector.done" // "0") | tonumber) >= $since and ((."rdf-table-connector.done" // "0") | tonumber) >= $since' \
                <<<"${state}" >/dev/null && break
            sleep 30
            run_watchdog
        done
        echo "Connect pod started ${connect_start}; state: $(jq -c '.data' <<<"${state}")"
        jq -e --argjson since "${since}" \
            '.data | ((."entity-table-connector.done" // "0") | tonumber) >= $since and ((."rdf-table-connector.done" // "0") | tonumber) >= $since' \
            <<<"${state}"
    else
        # Without it there is no job to judge against: the watchdog says so.
        [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    fi
    key=$(get_alerta_api_key)
    total=$(curl -s -H "Authorization: Key ${key}" "${ALERTA_URL}/api/alerts?event=ValidationConsistency&resource=shacl-validation" | jq '.total')
    [ "${total}" -ge 1 ]
    severity=$(curl -s -H "Authorization: Key ${key}" "${ALERTA_URL}/api/alerts?event=ConnectPods&resource=kafka-connect" | jq -r '.alerts[0].severity')
    [ "${severity}" = "normal" ]
}

# A job whose only statement fails each time it starts, as the validation in
# #1405 did: RAND_INTEGER(1) is always 0, and the planner can't know. It
# needs no record and writes none.
@test "a Flink job that fails again and again raises RestartLoop with its cause, and removing it closes the alert" {
    $SKIP
    [ "${VALIDATION_DEPLOYED}" != true ] || skip "runs once, where no validation takes the slots"
    bootstrap=$(kubectl -n "${NAMESPACE}" get beamsqltable alerts -o json | jq -r '.spec.kafka.properties."bootstrap.servers"')
    kubectl -n "${NAMESPACE}" apply -f - <<EOF
apiVersion: industry-fusion.com/v1alpha2
kind: BeamSqlTable
metadata:
  name: ${LOOP}
spec:
  name: watchdog_loop_e2e
  connector: kafka
  fields:
    - 'n': INT
  kafka:
    topic: ${LOOP}
    properties:
      bootstrap.servers: ${bootstrap}
  value:
    format: json
---
apiVersion: industry-fusion.com/v1alpha4
kind: BeamSqlStatementSet
metadata:
  name: ${LOOP}
spec:
  sqlstatements:
    - INSERT INTO watchdog_loop_e2e SELECT 1 / RAND_INTEGER(1);
  tables:
    - ${LOOP}
EOF
    # Its own name for the kept state: the platform's is about the validation.
    # The watchdog can't read that one, so it judges no consistency here.
    for _ in $(seq 1 20); do
        run_watchdog "STATEMENTSET=${LOOP}" "STATE_CONFIGMAP=${LOOP}"
        run kubectl -n "${NAMESPACE}" logs "job/${JOB}"
        echo "${output}"
        [[ "${output}" == *"[critical] ${LOOP}/RestartLoop"* ]] && break
        sleep 10
    done
    [[ "${output}" == *"[critical] ${LOOP}/RestartLoop: "*" restarts in 10 min"* ]]
    alert=$(alerts "event=RestartLoop&resource=${LOOP}")
    echo "${alert}"
    jq -e '.alerts[0] | .severity == "critical" and .timeout == 0 and (.text | contains("by zero"))' <<<"${alert}"

    kubectl -n "${NAMESPACE}" delete beamsqlstatementset "${LOOP}" --timeout=180s
    run_watchdog "STATEMENTSET=${LOOP}" "STATE_CONFIGMAP=${LOOP}"
    run kubectl -n "${NAMESPACE}" logs "job/${JOB}"
    echo "${output}"
    [[ "${output}" == *"[normal] ${LOOP}/RestartLoop: removed"* ]]
    jq -e '.alerts[0].severity == "normal"' <<<"$(alerts "event=RestartLoop&resource=${LOOP}")"
}

@test "a missing FlinkSessionJob of Core Services is critical" {
    $SKIP
    run_watchdog "CORE_SERVICES=no-core-services" "STATE_CONFIGMAP=${LOOP}"
    run kubectl -n "${NAMESPACE}" logs "job/${JOB}"
    echo "${output}"
    [[ "${output}" == *"[critical] no-core-services/CoreServicesState: missing"* ]]
}

# watch_stall: one run on the job of the test below, with a span of 2 minutes
watch_stall() {
    run_watchdog "STATEMENTSET=${STALL}" "SOURCE_STALL_SPAN=2m"
    kubectl -n "${NAMESPACE}" logs "job/${JOB}" -c watchdog | grep "${STALL}/Source"
}

# The job copies one topic to another. A quota on its producer lets it write
# next to nothing, so that it stops reading once its small buffer is full,
# and stays RUNNING.
@test "a job on a quiet topic with older records has no stall; one that stops reading raises SourceProgress" {
    $SKIP
    [ "${VALIDATION_DEPLOYED}" != true ] || skip "runs once, where no validation takes the slots"
    bootstrap=$(kubectl -n "${NAMESPACE}" get beamsqltable alerts -o json | jq -r '.spec.kafka.properties."bootstrap.servers"')
    start_kafka_tools
    for topic in in out; do kafka kafka-topics.sh --create --if-not-exists --topic "${STALL}-${topic}" --partitions 1 --replication-factor 1; done
    kafka kafka-configs.sh --alter --entity-type clients --entity-name "${STALL}" --add-config producer_byte_rate=1
    printf '{"a":"old"}\n{"a":"old"}\n' | kafka kafka-console-producer.sh --topic "${STALL}-in"
    kubectl -n "${NAMESPACE}" apply -f - <<EOF
apiVersion: industry-fusion.com/v1alpha2
kind: BeamSqlTable
metadata:
  name: ${STALL}-in
spec:
  name: watchdog_stall_in
  connector: kafka
  fields:
    - 'a': STRING
  kafka:
    topic: ${STALL}-in
    properties:
      bootstrap.servers: ${bootstrap}
    scan.startup.mode: latest-offset
  value:
    format: json
---
apiVersion: industry-fusion.com/v1alpha2
kind: BeamSqlTable
metadata:
  name: ${STALL}-out
spec:
  name: watchdog_stall_out
  connector: kafka
  fields:
    - 'a': STRING
  kafka:
    topic: ${STALL}-out
    properties:
      bootstrap.servers: ${bootstrap}
      client.id: ${STALL}
      buffer.memory: '65536'
      max.block.ms: '3600000'
      delivery.timeout.ms: '3600000'
  value:
    format: json
---
apiVersion: industry-fusion.com/v1alpha4
kind: BeamSqlStatementSet
metadata:
  name: ${STALL}
spec:
  sqlstatements:
    - INSERT INTO watchdog_stall_out SELECT a FROM watchdog_stall_in;
  tables:
    - ${STALL}-in
    - ${STALL}-out
EOF
    kubectl -n "${NAMESPACE}" wait --for=jsonpath='{.status.state}'=RUNNING "beamsqlstatementset/${STALL}" --timeout=300s

    # longer than the span: the job reports that it has read nothing, and all is well
    healthy=0
    start=$(date +%s)
    while [ $(( $(date +%s) - start )) -lt 180 ]; do
        seen=$(watch_stall || true)
        echo "${seen}"
        [[ "${seen}" != *"[critical]"* ]]
        [[ "${seen}" != *"/SourceProgress: reading"* ]] || healthy=$(( healthy + 1 ))
        sleep 15
    done
    [ "${healthy}" -ge 3 ]

    python3 -c "for _ in range(1000): print('{\"a\":\"' + 'x' * 1000 + '\"}')" | kafka kafka-console-producer.sh --topic "${STALL}-in"
    for _ in $(seq 1 20); do
        seen=$(watch_stall || true)
        echo "${seen}"
        [[ "${seen}" == *"[critical] ${STALL}/SourceProgress"* ]] && break
        sleep 15
    done
    [[ "${seen}" == *"[critical] ${STALL}/SourceProgress: 1 partition not read"* ]]
    [ "$(kubectl -n "${NAMESPACE}" get beamsqlstatementset "${STALL}" -o jsonpath='{.status.state}')" = RUNNING ]
    alert=$(alerts "event=SourceProgress&resource=${STALL}")
    echo "${alert}"
    jq -e --arg t "${STALL}-in partition 0" '.alerts[0] | .severity == "critical" and (.text | contains($t))' <<<"${alert}"

    kubectl -n "${NAMESPACE}" delete beamsqlstatementset "${STALL}" --timeout=180s
    seen=$(watch_stall)
    echo "${seen}"
    [[ "${seen}" == *"[normal] ${STALL}/SourceProgress: removed"* ]]
}
