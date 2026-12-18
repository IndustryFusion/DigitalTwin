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

# The platform watchdog raises the conditions under which the streaming
# validation can go silently WRONG: a key that went longer than the deployed
# Flink state TTL without a complete Debezium refresh while the job had state
# sits twice in pinned join state -- only emptying the state repairs that, so
# the alert is critical, latched and says so. A state emptied by a failover
# or a JobManager restart is rebuilt by the next complete refresh. These
# tests run the script from the helm template against a mocked kubectl, the
# Debezium log lines the watchdog reads, and a real local HTTP server standing
# in for Alerta and the Flink REST API, so the /dev/tcp transport is
# exercised end-to-end, on a clock the tests set.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

load in_image

TEMPLATE="${BATS_TEST_DIRNAME}/../../helm/charts/alerta/templates/platform-watchdog.yaml"

setup() {
    WORK="$(mktemp -d)"
    export WORK
    mkdir -p "${WORK}/bin"
    export MOCK_LOG="${WORK}/kubectl.log"
    export SINK_LOG="${WORK}/alerta-posts.log"
    : > "${MOCK_LOG}"
    : > "${SINK_LOG}"

    # Extract data."watchdog.sh" from the ConfigMap (the 4-space indented
    # block); the script itself contains no helm placeholders -- everything
    # arrives via env, exactly as the CronJob passes it.
    awk '/watchdog.sh: \|/{grab=1; next} grab && /^---/{grab=0} grab {sub(/^    /, ""); print}' \
        "${TEMPLATE}" > "${WORK}/watchdog.sh"

    # Alerta sink: answers 201 to every POST and appends each body to
    # SINK_LOG. Flink REST: answers a GET of /jobs/<id>[/exceptions|
    # /checkpoints] from ${WORK}/flink/{job,exceptions,checkpoints}.json, or
    # from ${WORK}/flink/<id>/ when that exists, 404 without job.json. Binds port 0 and reports the chosen port via a file.
    mkdir -p "${WORK}/flink"
    cat > "${WORK}/sink.py" <<'EOF'
import http.server
import json
import os
import sys

FLINK = os.path.join(os.path.dirname(sys.argv[1]), 'flink')
DEFAULTS = {'exceptions': b'{"exceptionHistory":{"entries":[]}}',
            'checkpoints': b'{"counts":{"completed":0,"restored":0},"latest":{}}'}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?')[0]
        kind = 'exceptions' if path.endswith('/exceptions') else 'checkpoints' if path.endswith('/checkpoints') else 'job'
        own = os.path.join(FLINK, path.split('/')[2])
        flink = own if os.path.isdir(own) else FLINK
        if path.endswith('/metrics'):
            # <metric>=<value> per line in sources; without "get" only the names
            name = os.path.join(flink, 'sources')
            lines = open(name).read().split() if os.path.exists(name) else []
            get = [q[4:].split(',') for q in self.path.partition('?')[2].split('&') if q.startswith('get=')]
            kind, lines = 'metrics', [dict(zip(('id', 'value'), x.rsplit('=', 1))) for x in lines]
            body = json.dumps([x for x in lines if x['id'] in get[0]] if get else [{'id': x['id']} for x in lines]).encode()
            down = os.path.exists(os.path.join(flink, 'metrics-down'))
            body = b'{"errors":["internal"]}' if down else body
            self.send_response(500 if down else 200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        name = os.path.join(flink, kind + '.json')
        if os.path.exists(name):
            body = open(name, 'rb').read()
        elif kind != 'job' and os.path.exists(os.path.join(flink, 'job.json')):
            body = DEFAULTS[kind]
        else:
            # as Flink 1.20.4 says it of a job it doesn't know
            known = os.path.exists(os.path.join(flink, 'down'))
            body = b'' if known else b'{"errors":["org.apache.flink.runtime.rest.NotFoundException: Job c0de not found"]}'
            self.send_response(404)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(n).decode()
        # an Alerta without its application (#1233): nginx answers, the app does not
        if os.path.exists(os.path.join(os.path.dirname(sys.argv[1]), 'alerta-down')):
            self.send_response(500)
            self.send_header('Content-Length', '27')
            self.end_headers()
            self.wfile.write(b'no python application found')
            return
        with open(sys.argv[1], 'a') as f:
            f.write(body + '\n')
        self.send_response(201)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'{}')

    def log_message(self, *args):
        pass


server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
with open(sys.argv[2], 'w') as f:
    f.write(str(server.server_address[1]))
server.serve_forever()
EOF
    python3 "${WORK}/sink.py" "${SINK_LOG}" "${WORK}/sink.port" &
    SINK_PID=$!
    export SINK_PID
    for _ in $(seq 1 50); do
        [ -s "${WORK}/sink.port" ] && break
        sleep 0.1
    done

    # kubectl mock: TTL, statementset state and job, JobManager start,
    # connector states and per-bridge replica counts come from env vars, the
    # Connect log from ${WORK}/connect.log, the watchdog's ConfigMap from
    # ${WORK}/state.json (written back on patch); every call is recorded.
    cat > "${WORK}/bin/kubectl" <<'EOF'
#!/bin/bash
echo "$*" >> "${MOCK_LOG}"
case "$*" in
    *"patch configmap platform-watchdog-state"*)
        [ "${MOCK_PATCH}" = "FAIL" ] && { echo 'Error from server (Forbidden)' >&2; exit 1; }
        # a JSON merge patch: null deletes a key, a key left out is kept
        while [ $# -gt 0 ] && [ "$1" != "-p" ]; do shift; done
        jq -c --argjson p "$2" '. + $p.data | with_entries(select(.value != null))' "${WORK}/state.json" > "${WORK}/state.new"
        mv "${WORK}/state.new" "${WORK}/state.json"
        # a resync changes its marks while the run is in progress
        if [ -n "${MOCK_RESYNC_WRITE}" ] && [ ! -e "${WORK}/resync.written" ]; then
            jq -c --argjson p "${MOCK_RESYNC_WRITE}" '. + $p | with_entries(select(.value != null))' "${WORK}/state.json" > "${WORK}/state.new"
            mv "${WORK}/state.new" "${WORK}/state.json"
            touch "${WORK}/resync.written"
        fi
        ;;
    *"get configmap platform-watchdog-state"*)
        [ -f "${WORK}/state.json" ] || exit 1
        printf '{"data":%s}' "$(cat "${WORK}/state.json")"
        ;;
    *"get beamsqlstatementsets"*"jsonpath={.status.job_id}"*)
        printf '%s' "${MOCK_JOB_ID}"
        ;;
    *"get beamsqlstatementsets"*"-o name"* | *"get flinksessionjob"*"-o name"*)
        # whether the job's resource exists: yes, GONE or ERROR
        [[ "$*" == *flinksessionjob* ]] && exists="${MOCK_CS_EXISTS}" || exists="${MOCK_SS_EXISTS}"
        if [ "${exists}" = "GONE" ]; then
            echo 'Error from server (NotFound): not found' >&2
            exit 1
        fi
        [ "${exists}" = "ERROR" ] && { echo 'Unable to connect to the server: net/http: TLS handshake timeout' >&2; exit 1; }
        echo "there"
        ;;
    *"get flinksessionjob"*"-o json")
        case "${MOCK_CS_EXISTS}" in
            GONE) echo 'Error from server (NotFound): not found' >&2; exit 1 ;;
            ERROR) echo 'Unable to connect to the server: net/http: TLS handshake timeout' >&2; exit 1 ;;
        esac
        printf '{"metadata":{"creationTimestamp":"%s"},"status":{"jobStatus":{"jobId":"%s"}}}' \
            "$(date -u -d "@${MOCK_CS_CREATED:-1795000000}" +%Y-%m-%dT%H:%M:%SZ)" "${MOCK_CS_JOB_ID}"
        ;;
    *"get flinksessionjob"*"jsonpath={.status.jobStatus.jobId}"*)
        printf '%s' "${MOCK_CS_JOB_ID}"
        ;;
    *"get pods"*"app=mqtt-bridge"*)
        [ "${MOCK_BRIDGE_LOG}" = "ERROR" ] && exit 1
        echo "pod/mqtt-bridge-0"
        ;;
    *"logs pod/mqtt-bridge-0"*)
        [ -f "${WORK}/bridge.log" ] && cat "${WORK}/bridge.log"
        ;;
    *"get pods"*"component=jobmanager"*)
        [ "${MOCK_JM}" = "ERROR" ] && exit 1
        [ -n "${MOCK_JM_STARTED}" ] && date -u -d "@${MOCK_JM_STARTED}" +%Y-%m-%dT%H:%M:%SZ
        ;;
    *"get pods"*"kafka-connect"*)
        [ "${MOCK_CONNECT_PODS}" = "ERROR" ] && exit 1
        # name, creation and container start for the check of the pods
        if [[ "$*" == *"creationTimestamp"* ]]; then
            state="${MOCK_CONNECT_POD:-running}"
            if [ "${state}" = "none-then-running" ]; then
                if [ -f "${WORK}/connect-listed" ]; then state=running; else : > "${WORK}/connect-listed"; state=none; fi
            fi
            case "${state}" in
                running) echo "kafka-connect-connect-0 2026-11-19T14:49:00Z 2026-11-19T14:50:00Z" ;;
                young) echo "kafka-connect-connect-0 $(date -u -d "@$(( ${WATCHDOG_NOW:-$(date +%s)} - 60 ))" +%Y-%m-%dT%H:%M:%SZ) " ;;
                crashing) echo "kafka-connect-connect-0 2026-11-19T10:00:00Z " ;;
                none) ;;
            esac
            exit 0
        fi
        # by name, or name and container start; a pod still starting has none
        if [[ "$*" == *"-o name"* ]]; then
            echo "pod/kafka-connect-connect-0"
        elif [ "${MOCK_CONNECT_STARTING}" = "yes" ]; then
            echo "kafka-connect-connect-0 "
        else
            echo "kafka-connect-connect-0 2026-11-19T14:50:00Z"
        fi
        ;;
    *"logs pod/kafka-connect-connect-0"*)
        [ "${MOCK_LOGS}" = "ERROR" ] && exit 1
        cat "${WORK}/connect.log"
        ;;
    *"get kafkaconnectors"*)
        [[ "$*" =~ get\ kafkaconnectors\ ([a-z-]+) ]] || exit 1
        var="MOCK_CONNECTOR_${BASH_REMATCH[1]//-/_}"
        if [ "${!var}" = "MISSING" ]; then
            echo "Error from server (NotFound): kafkaconnectors.kafka.strimzi.io \"${BASH_REMATCH[1]}\" not found" >&2
            exit 1
        fi
        if [ "${!var}" = "ERROR" ]; then
            echo "Unable to connect to the server: net/http: TLS handshake timeout" >&2
            exit 1
        fi
        [ -n "${MOCK_KUBECTL_WARNING}" ] && echo "${MOCK_KUBECTL_WARNING}" >&2
        read -r connector task <<<"${!var:-RUNNING RUNNING}"
        printf '{"status":{"connectorStatus":{"connector":{"state":"%s"},"tasks":[{"id":0,"state":"%s"}]}}}' "${connector}" "${task}"
        ;;
    *"get beamsqlstatementsets"*"jsonpath={.spec.sqlsettings}"*)
        if [ -n "${MOCK_NO_TTL}" ]; then
            printf '[{"parallelism.default":"2"}]'
            exit 0
        fi
        if [ -n "${MOCK_TTL}" ]; then
            printf '[{"table.exec.state.ttl":"%s"}]' "${MOCK_TTL}"
            exit 0
        fi
        exit 1
        ;;
    *"get beamsqlstatementsets"*"jsonpath={.status.state}"*)
        printf '%s' "${MOCK_SS_STATE}"
        ;;
    *"get deployment"*)
        [[ "$*" =~ get\ deployment\ ([a-z-]+) ]] || exit 1
        var="MOCK_DEPLOY_${BASH_REMATCH[1]//-/_}"
        val="${!var:-1 1}"
        [ "${val}" = "MISSING" ] && exit 1
        printf '%s' "${val}"
        ;;
esac
exit 0
EOF
    chmod +x "${WORK}/bin/kubectl"
    export PATH="${WORK}/bin:${PATH}"

    export NAMESPACE=iff
    export ALERTA_HOST=127.0.0.1
    ALERTA_PORT="$(cat "${WORK}/sink.port")"
    export ALERTA_PORT
    export ALERTA_API_KEY=test-key
    export FALLBACK_TTL="3600 s"
    export FLINK_HOST=127.0.0.1
    export FLINK_PORT="${ALERTA_PORT}"
    # keep the default healthy: statementset running, its job started at B
    # and refreshed at B+100, the watchdog observing since before, one bridge
    export MOCK_TTL="600 s"
    export MOCK_SS_STATE="RUNNING"
    export MOCK_JOB_ID=5ca51a5f717ed2d9a0c16efc2c820b3a
    export MOCK_JM_STARTED=$(( B - 60 ))
    export MOCK_CS_JOB_ID=c0de5e881ce5
    export BRIDGES="mqtt-bridge"
    # the tests jump the clock between runs; the gap in the watchdog's own
    # runs has a test of its own
    export RUN_GAP=1000000
    printf '{"state":"RUNNING","start-time":%d000,"timestamps":{"RUNNING":%d000},"vertices":[{"id":"v1"}]}' "${B}" "${B}" > "${WORK}/flink/job.json"
    mkdir "${WORK}/flink/${MOCK_CS_JOB_ID}"
    cp "${WORK}/flink/job.json" "${WORK}/flink/${MOCK_CS_JOB_ID}/job.json"
    # what the Kafka tools wrote: no records anywhere
    export OFFSETS_DIR="${WORK}/offsets" FLINK_RECHECK_S=0
    mkdir "${OFFSETS_DIR}"
    printf 'iff.ngsild.attributes:0:0\niff.ngsild.attributes:1:0\niff.rdf:0:0\n' | tee "${OFFSETS_DIR}/start" > "${OFFSETS_DIR}/end"
    position attributes 0 -1
    position attributes 0 -1 "${MOCK_CS_JOB_ID}"
    printf '{"observing_since":"%d"}' $(( B - 10 )) > "${WORK}/state.json"
    : > "${WORK}/connect.log"
    refresh $(( B + 100 )) $(( B + 105 ))
    export WATCHDOG_NOW=$(( B + 200 ))
}

# The job starts at B; TTL 600 s, late after 540 s.
B=1795100000

# refresh <start> <end>: a complete Debezium snapshot of both connectors
refresh() {
    local c
    for c in entity-table-connector rdf-table-connector; do
        printf '%s INFO [%s|task-0] Snapshot step 1 - Preparing (io.debezium.relational.RelationalSnapshotChangeEventSource)\n' \
            "$(date -u -d "@$1" '+%Y-%m-%d %H:%M:%S'),217" "${c}" >> "${WORK}/connect.log"
        printf '%s INFO [%s|task-0] Snapshot ended with SnapshotResult [status=COMPLETED, offset=x] (io.debezium.pipeline.source.AbstractSnapshotChangeEventSource)\n' \
            "$(date -u -d "@$2" '+%Y-%m-%d %H:%M:%S'),374" "${c}" >> "${WORK}/connect.log"
    done
}

# failover <time>: the job failed over then (restored from no checkpoint)
failover() {
    printf '{"exceptionHistory":{"entries":[{"timestamp":%d000}]}}' "$1" > "${WORK}/flink/exceptions.json"
}

# position <topic> <partition> <currentOffset> [<job id>]: what a source of the job reports, beside its others
position() {
    local file="${WORK}/flink${4:+/$4}/sources" id="0.Source__a[1].KafkaSourceReader.topic.iff_ngsild_$1.partition.$2.currentOffset"
    touch "${file}"
    grep -vF "${id}=" "${file}" > "${file}.new" || true
    echo "${id}=$3" >> "${file}.new"
    mv "${file}.new" "${file}"
}

# records <topic> <partition> <start> <end>: what the partition holds
records() {
    local f v="$3"
    for f in start end; do
        grep -v "^iff.ngsild.$1:$2:" "${OFFSETS_DIR}/${f}" > "${OFFSETS_DIR}/${f}.new" || true
        echo "iff.ngsild.$1:$2:${v}" >> "${OFFSETS_DIR}/${f}.new"
        mv "${OFFSETS_DIR}/${f}.new" "${OFFSETS_DIR}/${f}"
        v="$4"
    done
}

# consistency: the last ValidationConsistency alert posted
consistency() {
    grep '"event":"ValidationConsistency"' "${SINK_LOG}" | tail -1
}

# resync_marks <json object>: the marks of a resync (make shacl-resync) in
# the watchdog's ConfigMap, beside its own state
resync_marks() {
    jq -c --argjson m "$1" '. + $m | with_entries(select(.value != null))' "${WORK}/state.json" > "${WORK}/state.new"
    mv "${WORK}/state.new" "${WORK}/state.json"
}

# running <step>: a resync marked as running since B+150, in that step
running() {
    resync_marks "$(jq -nc --arg step "$1" --arg since $(( B + 150 )) --arg deadline $(( B + 5000 )) \
        '{resync_since: $since, resync_step: $step, resync_deadline: $deadline}')"
}

teardown() {
    kill "${SINK_PID}" 2>/dev/null || true
    rm -rf "${WORK}"
}

@test "a healthy platform posts only normal (clearing) alerts" {
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
    [[ "${output}" == *"[normal] shacl-validation/StatementsetState"* ]]
    [[ "${output}" == *"[normal] mqtt-bridge/BridgeHealth"* ]]
    [[ "${output}" == *"[normal] entity-table-connector/ConnectorState: RUNNING RUNNING"* ]]
    run ! grep -qE '"severity":"(critical|warning)"' "${SINK_LOG}"
    grep -qF '"service":["System"]' "${SINK_LOG}"
    jq -e '."rdf-table-connector.done" == "1795100105"' "${WORK}/state.json"
}

@test "an Alerta that does not accept alerts is reported outside it: CRITICAL and a failed run (#1233)" {
    touch "${WORK}/alerta-down"
    run run_script watchdog.sh
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"WARN: alerta returned HTTP 500"* ]]
    [[ "${output}" == *"CRITICAL: alerta did not accept"*"the platform's alerts are not delivered"* ]]
    # every check still ran: the run is complete, only its delivery failed
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
    [ ! -s "${SINK_LOG}" ]
}

@test "the run succeeds again once Alerta accepts alerts" {
    touch "${WORK}/alerta-down"
    run run_script watchdog.sh
    [ "${status}" -ne 0 ]
    rm "${WORK}/alerta-down"
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" != *"CRITICAL: alerta"* ]]
}

@test "the watchdog's failed run is a failed Job, not retried into the next schedule (#1233)" {
    job=$(awk '/^kind: CronJob/{grab=1} grab' "${TEMPLATE}")
    grep -qE '^      backoffLimit: 0$' <<<"${job}"
    grep -qE '^          restartPolicy: Never$' <<<"${job}"
}

@test "Alerta's probes ask the application, not nginx (#1233)" {
    deployment="${BATS_TEST_DIRNAME}/../../helm/charts/alerta/templates/deployment.yaml"
    for probe in livenessProbe readinessProbe; do
        awk -v p="${probe}:" '$1 == p {grab=1; next} grab && /^          [a-zA-Z]/ {exit} grab' "${deployment}" \
            | grep -qE '^ +path: /api/config$'
    done
}

@test "a refresh that dies halfway does not count: the refresh is late" {
    WATCHDOG_NOW=$(( B + 300 )) run_script watchdog.sh >/dev/null
    printf '%s INFO [rdf-table-connector|task-0] Snapshot step 1 - Preparing (x)\n' \
        "$(date -u -d "@$(( B + 500 ))" '+%Y-%m-%d %H:%M:%S'),100" >> "${WORK}/connect.log"
    export WATCHDOG_NOW=$(( B + 700 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: refresh late"* ]]
    consistency | grep -q 'REFRESH LATE: .*rdf-table-connector (last complete refresh 2026-11-19T14:55:00Z, window closes 2026-11-19T15:05:00Z)'
}

@test "young pods without a refresh since the state was emptied: rebuilding" {
    : > "${WORK}/connect.log"
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding"* ]]
    consistency | grep -q 'REBUILDING -- REFRESH REQUIRED.*the job 5ca51a5f717ed2d9a0c16efc2c820b3a started.*No complete refresh of entity-table-connector, rdf-table-connector since'
}

@test "a failover without a checkpoint empties the state: rebuilding until the next refresh" {
    failover $(( B + 300 ))
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:20Z"* ]]
    consistency | grep -q 'failed over and restarted without a checkpoint. No checkpoint can restore the state: checkpointing is disabled'
    consistency | grep -q 'the kafka-connect-restart cron triggers one by 2026-11-19T15:03:20Z'
    refresh $(( B + 400 )) $(( B + 405 ))
    export WATCHDOG_NOW=$(( B + 420 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "a failover restored from a checkpoint keeps the state" {
    failover $(( B + 300 ))
    printf '{"counts":{"completed":3,"restored":1},"latest":{"restored":{"id":9,"restore_timestamp":%d000}},"history":[]}' $(( B + 301 )) > "${WORK}/flink/checkpoints.json"
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "a JobManager restart without a checkpoint empties the state" {
    export MOCK_JM_STARTED=$(( B + 300 ))
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:20Z"* ]]
    consistency | grep -q 'the Flink JobManager restarted and relaunched the job'
}

@test "a missed window is inconsistent, critical without timeout, and names the repair" {
    run_script watchdog.sh >/dev/null
    refresh $(( B + 750 )) $(( B + 760 ))
    export WATCHDOG_NOW=$(( B + 800 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: inconsistent since 2026-11-19T15:05:00Z"* ]]
    consistency | jq -e '.timeout == 0'
    consistency | grep -q 'INCONSISTENT -- FRESH VALIDATION JOB REQUIRED. entity-table-connector: no complete refresh from 2026-11-19T14:55:00Z until 2026-11-19T15:06:00Z, 660s, longer than the state TTL of 600s'
    # the repair: the resync with a fresh job, its steps in their order
    consistency | grep -q 'Repair: run make shacl-resync REPLACE=fresh in semantic-model/shacl2flink, which stops the shacl-validation job, empties its topics, closes the open alerts of service SHACL Validator, restarts Core Services (core-services-job) without state, starts the job and waits until a complete refresh has been processed'
    consistency | grep -q 'No checkpoint can restore the state: checkpointing is disabled'
}

@test "no complete refresh within the ttl is inconsistent before any refresh comes" {
    run_script watchdog.sh >/dev/null
    export WATCHDOG_NOW=$(( B + 720 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
    consistency | grep -q 'no complete refresh since 2026-11-19T14:55:00Z, 620s'
}

@test "the inconsistency stays through the next refresh and every run, until the state is emptied" {
    run_script watchdog.sh >/dev/null
    WATCHDOG_NOW=$(( B + 720 )) run_script watchdog.sh >/dev/null
    refresh $(( B + 800 )) $(( B + 805 ))
    WATCHDOG_NOW=$(( B + 820 )) run_script watchdog.sh >/dev/null
    consistency | jq -e '.severity == "critical"'
    # an alert closed by hand is raised again by the next run
    WATCHDOG_NOW=$(( B + 940 )) run_script watchdog.sh >/dev/null
    [ "$(grep -c '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}")" -eq 3 ]
    # emptied after it: rebuilding, then consistent after the next refresh
    failover $(( B + 1000 ))
    export WATCHDOG_NOW=$(( B + 1010 ))
    run run_script watchdog.sh
    [[ "${output}" == *"inconsistency of "*" ended: state emptied at 2026-11-19T15:10:00Z"* ]]
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding"* ]]
    refresh $(( B + 1100 )) $(( B + 1105 ))
    export WATCHDOG_NOW=$(( B + 1120 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "the alert names a checkpoint taken before the state went stale" {
    printf '{"counts":{"completed":2,"restored":0},"latest":{},"history":[{"id":7,"status":"COMPLETED","latest_ack_timestamp":%d000,"external_path":"s3://flink/checkpoints/chk-7"},{"id":8,"status":"COMPLETED","latest_ack_timestamp":%d000,"external_path":"s3://flink/checkpoints/chk-8"}]}' \
        $(( B + 300 )) $(( B + 900 )) > "${WORK}/flink/checkpoints.json"
    run_script watchdog.sh >/dev/null
    export WATCHDOG_NOW=$(( B + 720 ))
    run run_script watchdog.sh
    consistency | grep -q 'Instead of the resync, restoring checkpoint #7 completed at 2026-11-19T14:58:20Z (s3://flink/checkpoints/chk-7)'
}

@test "checkpoints taken only after the state went stale cannot restore it" {
    printf '{"counts":{"completed":1,"restored":0},"latest":{},"history":[{"id":8,"status":"COMPLETED","latest_ack_timestamp":%d000,"external_path":"s3://flink/checkpoints/chk-8"}]}' \
        $(( B + 900 )) > "${WORK}/flink/checkpoints.json"
    run_script watchdog.sh >/dev/null
    export WATCHDOG_NOW=$(( B + 720 ))
    run run_script watchdog.sh
    consistency | grep -q "No checkpoint in Flink's recent checkpoint history was taken before the state went stale"
}

@test "without the job from Flink the consistency is not assessed, naming why" {
    run_script watchdog.sh >/dev/null
    mv "${WORK}/flink/job.json" "${WORK}/flink/job.off"
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    consistency | grep -q "can't be assessed: Flink does not answer for the job 5ca51a5f717ed2d9a0c16efc2c820b3a. No inconsistency is raised or ended"
    export MOCK_JOB_ID=""
    run run_script watchdog.sh
    consistency | grep -q "can't be assessed: the statementset reports no job"
}

@test "a kept inconsistency stays critical while Flink is down" {
    run_script watchdog.sh >/dev/null
    WATCHDOG_NOW=$(( B + 720 )) run_script watchdog.sh >/dev/null
    mv "${WORK}/flink/job.json" "${WORK}/flink/job.off"
    export WATCHDOG_NOW=$(( B + 740 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
    consistency | jq -e '.timeout == 0'
    consistency | grep -q "The consistency can't be checked again now: Flink does not answer"
}

@test "a KafkaConnector that can't be read for another reason posts nothing" {
    export MOCK_CONNECTOR_rdf_table_connector=ERROR
    run run_script watchdog.sh
    [[ "${output}" == *"KafkaConnector rdf-table-connector not readable, ConnectorState not posted"* ]]
    run ! grep -q '"resource":"rdf-table-connector"' "${SINK_LOG}"
}

@test "a failed read of the Connect pods or their log is no answer: nothing is judged" {
    run_script watchdog.sh >/dev/null
    export MOCK_CONNECT_PODS=ERROR
    export WATCHDOG_NOW=$(( B + 702 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    consistency | grep -q "can't be assessed: the Connect pods can't be listed"
    unset MOCK_CONNECT_PODS
    export MOCK_LOGS=ERROR
    run run_script watchdog.sh
    consistency | grep -q "can't be assessed: the log of kafka-connect-connect-0 can't be read"
}

@test "a Connect pod still starting has no log yet, which is not unknown" {
    export MOCK_CONNECT_STARTING=yes
    export MOCK_LOGS=ERROR
    run run_script watchdog.sh
    [[ "${output}" != *"ValidationConsistency: unknown"* ]]
    # no refresh is known from a pod without a log
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding"* ]]
}

@test "a JobManager restart seen through an unreadable run is still rebuilding" {
    run_script watchdog.sh >/dev/null
    MOCK_JM=ERROR WATCHDOG_NOW=$(( B + 320 )) run_script watchdog.sh >/dev/null
    export MOCK_JM_STARTED=$(( B + 310 ))
    export WATCHDOG_NOW=$(( B + 440 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:30Z"* ]]
}

@test "a job started from a checkpoint keeps its state: a latch does not end" {
    run_script watchdog.sh >/dev/null
    WATCHDOG_NOW=$(( B + 720 )) run_script watchdog.sh >/dev/null
    printf '{"state":"RUNNING","start-time":%d000}' $(( B + 800 )) > "${WORK}/flink/job.json"
    printf '{"counts":{"completed":1,"restored":1},"latest":{"restored":{"id":3,"restore_timestamp":%d000}},"history":[]}' $(( B + 801 )) > "${WORK}/flink/checkpoints.json"
    export WATCHDOG_NOW=$(( B + 820 ))
    run run_script watchdog.sh
    [[ "${output}" != *"ended"* ]]
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
}

@test "a failed read of the JobManager pod is no answer: nothing is judged" {
    export MOCK_JM_STARTED=$(( B + 300 ))
    WATCHDOG_NOW=$(( B + 320 )) run_script watchdog.sh >/dev/null
    export MOCK_JM=ERROR
    export WATCHDOG_NOW=$(( B + 720 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    consistency | grep -q "the start of the Flink JobManager can't be read"
    run ! grep -q '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}"
}

@test "a kubectl warning on stderr does not keep a failed connector from being reported" {
    export MOCK_KUBECTL_WARNING="Warning: couldn't get resource list for metrics.k8s.io/v1beta1"
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] rdf-table-connector/ConnectorState: RUNNING FAILED"* ]]
}

@test "a ConfigMap that can't be written is reported" {
    export MOCK_PATCH=FAIL
    run -0 --separate-stderr run_script watchdog.sh
    [[ "${output}" == *"[warning] platform-watchdog/WatchdogState: kept state not writable"* ]]
    run ! grep -q '"event":"WatchdogState".*"severity":"normal"' "${SINK_LOG}"
    run ! grep -q '"event":"ValidationConsistency"' "${SINK_LOG}"
}

@test "kafka-connect without a running pod is critical at the next run" {
    export CONNECT_RECHECK_S=0
    export MOCK_CONNECT_POD=crashing
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] kafka-connect/ConnectPods: no running pod"* ]]
    export MOCK_CONNECT_POD=none
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] kafka-connect/ConnectPods: no running pod"* ]]
}

@test "a kafka-connect pod just replaced is starting, and a moment without a pod is looked at again" {
    export CONNECT_RECHECK_S=0
    export MOCK_CONNECT_POD=young
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] kafka-connect/ConnectPods: starting"* ]]
    export MOCK_CONNECT_POD=none-then-running
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] kafka-connect/ConnectPods: running"* ]]
}

@test "kafka-connect running again closes the alert" {
    export CONNECT_RECHECK_S=0
    export MOCK_CONNECT_POD=crashing
    run_script watchdog.sh >/dev/null
    grep -q '"resource":"kafka-connect","event":"ConnectPods".*"severity":"critical"' "${SINK_LOG}"
    export MOCK_CONNECT_POD=running
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] kafka-connect/ConnectPods: running"* ]]
    grep '"event":"ConnectPods"' "${SINK_LOG}" | tail -1 | grep -q '"severity":"normal"'
}

@test "kafka-connect pods that can't be listed post nothing" {
    export MOCK_CONNECT_PODS=ERROR
    run run_script watchdog.sh
    [[ "${output}" == *"kafka-connect pods not readable, ConnectPods not posted"* ]]
    run ! grep -q '"event":"ConnectPods"' "${SINK_LOG}"
}

@test "an open ResyncRecency alert of the replaced check is closed" {
    run run_script watchdog.sh
    grep -q '"resource":"kafka-connect","event":"ResyncRecency".*"severity":"normal"' "${SINK_LOG}"
}

@test "a KafkaConnector that does not exist warns" {
    export CONNECTORS="entity-table-connector no-such-connector"
    export MOCK_CONNECTOR_no_such_connector=MISSING
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] no-such-connector/ConnectorState: not found"* ]]
}

@test "an ended inconsistency is removed from the ConfigMap and does not come back" {
    run_script watchdog.sh >/dev/null
    WATCHDOG_NOW=$(( B + 720 )) run_script watchdog.sh >/dev/null
    jq -e 'has("latch_reason")' "${WORK}/state.json"
    failover $(( B + 1000 ))
    refresh $(( B + 1100 )) $(( B + 1105 ))
    WATCHDOG_NOW=$(( B + 1120 )) run_script watchdog.sh >/dev/null
    jq -e 'has("latch_reason") | not' "${WORK}/state.json"
    # Flink answers nothing about failovers for a run: the latch stays gone
    printf '' > "${WORK}/flink/exceptions.json"
    export WATCHDOG_NOW=$(( B + 1240 ))
    run run_script watchdog.sh
    [[ "${output}" != *"[critical] shacl-validation/ValidationConsistency"* ]]
}

@test "an empty answer from Flink is no answer: the consistency is not assessed" {
    failover $(( B + 300 ))
    WATCHDOG_NOW=$(( B + 320 )) run_script watchdog.sh >/dev/null
    printf '' > "${WORK}/flink/exceptions.json"
    export WATCHDOG_NOW=$(( B + 340 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    jq -e '.reset == "1795100300"' "${WORK}/state.json"
}

@test "once Flink answers again after longer than the gap limit the watchdog observes anew" {
    export RUN_GAP=150
    WATCHDOG_NOW=$(( B + 200 )) run_script watchdog.sh >/dev/null
    mv "${WORK}/flink/job.json" "${WORK}/flink/job.off"
    for t in 320 440 560 680; do WATCHDOG_NOW=$(( B + t )) run_script watchdog.sh >/dev/null; done
    refresh $(( B + 750 )) $(( B + 760 ))
    mv "${WORK}/flink/job.off" "${WORK}/flink/job.json"
    export WATCHDOG_NOW=$(( B + 800 ))
    run run_script watchdog.sh
    [[ "${output}" == *"could not be read since 2026-11-19T14:58:40Z: observing anew"* ]]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "one unreadable run is like a skipped run: a window missed across it is still found" {
    export RUN_GAP=150
    for t in 200 320 440 560; do WATCHDOG_NOW=$(( B + t )) run_script watchdog.sh >/dev/null; done
    MOCK_LOGS=ERROR WATCHDOG_NOW=$(( B + 680 )) run_script watchdog.sh >/dev/null
    refresh $(( B + 690 )) $(( B + 760 ))
    export WATCHDOG_NOW=$(( B + 800 ))
    run run_script watchdog.sh
    [[ "${output}" != *"observing anew"* ]]
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
}

@test "a gap in the watchdog's own runs starts the history anew instead of latching" {
    unset RUN_GAP
    run_script watchdog.sh >/dev/null
    : > "${WORK}/connect.log"
    refresh $(( B + 750 )) $(( B + 760 ))
    export WATCHDOG_NOW=$(( B + 800 ))
    run run_script watchdog.sh
    [[ "${output}" == *"no run since 2026-11-19T14:56:40Z: the refreshes in between are unknown, observing anew"* ]]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "a refresh older than the ttl before the watchdog observed is not latched at once" {
    printf '{"observing_since":"%d"}' $(( B + 800 )) > "${WORK}/state.json"
    export WATCHDOG_NOW=$(( B + 800 ))
    run run_script watchdog.sh
    [[ "${output}" != *"[critical] shacl-validation/ValidationConsistency"* ]]
    export WATCHDOG_NOW=$(( B + 1500 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
}

@test "a state emptied before the watchdog observed becomes inconsistent a ttl after it began" {
    printf '{"observing_since":"%d"}' $(( B + 50 )) > "${WORK}/state.json"
    : > "${WORK}/connect.log"
    WATCHDOG_NOW=$(( B + 100 )) run_script watchdog.sh >/dev/null
    export WATCHDOG_NOW=$(( B + 620 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: no refresh seen yet"* ]]
    consistency | grep -q 'NOT ASSESSED YET: no complete refresh of entity-table-connector, rdf-table-connector seen since the watchdog began observing at 2026-11-19T14:54:10Z'
    export WATCHDOG_NOW=$(( B + 700 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
}

@test "an error answer from Flink is no answer either" {
    failover $(( B + 300 ))
    WATCHDOG_NOW=$(( B + 320 )) run_script watchdog.sh >/dev/null
    printf '{"errors":["Service temporarily unavailable"]}' > "${WORK}/flink/exceptions.json"
    export WATCHDOG_NOW=$(( B + 340 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: unknown"* ]]
    jq -e '.reset == "1795100300"' "${WORK}/state.json"
}

@test "a refresh before the watchdog observed is not the start of a gap" {
    printf '{"observing_since":"%d"}' $(( B + 800 )) > "${WORK}/state.json"
    WATCHDOG_NOW=$(( B + 800 )) run_script watchdog.sh >/dev/null
    refresh $(( B + 900 )) $(( B + 905 ))
    export WATCHDOG_NOW=$(( B + 920 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "no refresh within the ttl after the state was emptied is inconsistent" {
    : > "${WORK}/connect.log"
    export WATCHDOG_NOW=$(( B + 700 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency"* ]]
    consistency | grep -q 'no complete refresh since the state was emptied at 2026-11-19T14:53:20Z'
}

@test "installed on a running platform, the time before it observed is not judged" {
    printf '{"observing_since":"%d"}' $(( B + 5000 )) > "${WORK}/state.json"
    : > "${WORK}/connect.log"
    refresh $(( B + 4900 )) $(( B + 4905 ))
    export WATCHDOG_NOW=$(( B + 5000 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "without its ConfigMap the watchdog does not judge, leaves the alert as it was and warns" {
    rm "${WORK}/state.json"
    run -0 --separate-stderr run_script watchdog.sh
    # shellcheck disable=SC2154  # stderr is assigned by run --separate-stderr
    [[ "${stderr}" == *"configmap platform-watchdog-state not readable: the consistency is not judged"* ]]
    [[ "${output}" == *"[warning] platform-watchdog/WatchdogState: kept state not readable"* ]]
    run ! grep -q '"event":"ValidationConsistency"' "${SINK_LOG}"
    run ! grep -q "patch configmap" "${MOCK_LOG}"
    printf '{"observing_since":"%d"}' $(( B - 10 )) > "${WORK}/state.json"
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] platform-watchdog/WatchdogState"* ]]
}

@test "a running connector whose heartbeat fails is critical, and normal again once it works" {
    printf '%s ERROR [rdf-table-connector|task-0] Could not execute heartbeat action (Error: 42P01) (io.debezium.heartbeat.DatabaseHeartbeatImpl:60)\n' \
        "$(date -u -d "@$(( B + 150 ))" '+%Y-%m-%d %H:%M:%S'),286" >> "${WORK}/connect.log"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] rdf-table-connector/ConnectorState: heartbeat failing"* ]]
    [[ "${output}" == *"[normal] entity-table-connector/ConnectorState: RUNNING RUNNING"* ]]
    grep '"resource":"rdf-table-connector"' "${SINK_LOG}" | grep '"event":"ConnectorState"' | tail -1 | jq -e '.text | contains("Error: 42P01") and contains("debezium-heartbeat-tables")'
    : > "${WORK}/connect.log"
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] rdf-table-connector/ConnectorState: RUNNING RUNNING"* ]]
}

@test "a failed connector task is critical, and normal again once it runs" {
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] rdf-table-connector/ConnectorState: RUNNING FAILED"* ]]
    grep -q '"resource":"rdf-table-connector","event":"ConnectorState".*"severity":"critical"' "${SINK_LOG}"
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING RUNNING"
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] rdf-table-connector/ConnectorState: RUNNING RUNNING"* ]]
}

@test "an unreadable statementset falls back to the helm ttl value" {
    export MOCK_TTL=""
    export MOCK_SS_STATE=""
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"falling back to helm value 3600 s"* ]]
    [[ "${output}" == *"[critical] shacl-validation/StatementsetState: not found"* ]]
}

@test "without a state ttl no window closes: long after the last refresh it is consistent" {
    export MOCK_NO_TTL=1
    export WATCHDOG_NOW=$(( B + 100000 ))
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"has no state ttl"* ]]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
    run ! grep -q '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}"
}

@test "without a state ttl an emptied state is rebuilding until a refresh, never inconsistent" {
    export MOCK_NO_TTL=1
    failover $(( B + 300 ))
    export WATCHDOG_NOW=$(( B + 50000 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:20Z"* ]]
    consistency | grep -q 'The state has no TTL, so no periodic refresh comes: the kafka-connect-restart cronjob restarts kafka-connect within minutes when the job.s state was emptied after the newest Connect pod was created'
    refresh $(( B + 50100 )) $(( B + 50105 ))
    export WATCHDOG_NOW=$(( B + 50200 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "without a state ttl a gap longer than a quarter of the helm ttl observes anew" {
    # flink.ttl 3600 s: the limit is 900 s. The state was emptied and a refresh
    # came while the watchdog did not run, in a Connect pod gone since.
    export MOCK_NO_TTL=1
    unset RUN_GAP
    failover $(( B + 300 ))
    export WATCHDOG_NOW=$(( B + 400 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:20Z"* ]]
    : > "${WORK}/connect.log"
    export WATCHDOG_NOW=$(( B + 1400 ))
    run run_script watchdog.sh
    [[ "${output}" == *"no run since 2026-11-19T15:00:00Z: the refreshes in between are unknown, observing anew"* ]]
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: no refresh seen yet"* ]]
    [[ "${output}" != *"rebuilding since"* ]]
    run ! grep -q '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}"
}

@test "without a state ttl a gap within a quarter of the helm ttl is like a skipped run" {
    export MOCK_NO_TTL=1
    unset RUN_GAP
    failover $(( B + 300 ))
    WATCHDOG_NOW=$(( B + 400 )) run_script watchdog.sh >/dev/null
    : > "${WORK}/connect.log"
    export WATCHDOG_NOW=$(( B + 1200 ))
    run run_script watchdog.sh
    [[ "${output}" != *"observing anew"* ]]
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since 2026-11-19T14:58:20Z"* ]]
}

@test "without a state ttl Flink answering again after a quarter of the helm ttl observes anew" {
    export MOCK_NO_TTL=1
    unset RUN_GAP
    WATCHDOG_NOW=$(( B + 200 )) run_script watchdog.sh >/dev/null
    mv "${WORK}/flink/job.json" "${WORK}/flink/job.off"
    for t in 500 800 1100 1400; do WATCHDOG_NOW=$(( B + t )) run_script watchdog.sh >/dev/null; done
    mv "${WORK}/flink/job.off" "${WORK}/flink/job.json"
    export WATCHDOG_NOW=$(( B + 1500 ))
    run run_script watchdog.sh
    [[ "${output}" == *"could not be read since 2026-11-19T15:01:40Z: observing anew"* ]]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "without a state ttl a refresh still in the log is consistent after a long gap" {
    export MOCK_NO_TTL=1
    unset RUN_GAP
    run_script watchdog.sh >/dev/null
    export WATCHDOG_NOW=$(( B + 100000 ))
    run run_script watchdog.sh
    [[ "${output}" == *"observing anew"* ]]
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "without a state ttl the connector and Connect pod alerts quote no ttl and name the restarter's trigger" {
    export MOCK_NO_TTL=1
    export CONNECT_RECHECK_S=0
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    export MOCK_CONNECT_POD=crashing
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] rdf-table-connector/ConnectorState: RUNNING FAILED"* ]]
    [[ "${output}" == *"[critical] kafka-connect/ConnectPods: no running pod"* ]]
    grep '"event":"ConnectorState"' "${SINK_LOG}" | grep '"severity":"critical"' \
        | grep -q 'restarts kafka-connect while a connector or task is FAILED or UNASSIGNED'
    grep '"event":"ConnectPods"' "${SINK_LOG}" | grep -q 'The state has no TTL, so nothing expires meanwhile'
    run ! grep -E '"event":"(ConnectorState|ConnectPods)".*(state TTL|3153600000)' "${SINK_LOG}"
}

@test "with a state ttl the connector and Connect pod alerts keep the ttl" {
    export CONNECT_RECHECK_S=0
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    export MOCK_CONNECT_POD=crashing
    run run_script watchdog.sh
    grep '"event":"ConnectorState".*"severity":"critical"' "${SINK_LOG}" | grep -q 'longer than the state TTL (600s)'
    grep '"event":"ConnectPods"' "${SINK_LOG}" | grep -q 'longer than the state TTL (600s)'
}

@test "a non-RUNNING statementset is critical with the state in the value" {
    export MOCK_SS_STATE="DEPLOYMENTFAILURE"
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"[critical] shacl-validation/StatementsetState: DEPLOYMENTFAILURE"* ]]
    grep -q '"resource":"shacl-validation".*"severity":"critical".*DEPLOYMENTFAILURE' "${SINK_LOG}"
}

@test "a bridge with zero ready pods is critical, a degraded one warns" {
    export BRIDGES="mqtt-bridge alerta-bridge"
    export MOCK_DEPLOY_mqtt_bridge="1 "
    export MOCK_DEPLOY_alerta_bridge="2 1"
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"[critical] mqtt-bridge/BridgeHealth: 0/1 ready"* ]]
    [[ "${output}" == *"[warning] alerta-bridge/BridgeHealth: 1/2 ready"* ]]
}

@test "a bridge deliberately scaled to zero warns instead of paging critical" {
    export MOCK_DEPLOY_mqtt_bridge="0 "
    run run_script watchdog.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"[warning] mqtt-bridge/BridgeHealth: scaled to zero"* ]]
}

@test "an unreachable alerta is logged, every check still runs, and the run fails (#1233)" {
    # Alerta is the watchdog's only channel: before #1233 an unreachable one only made a log line, and an Alerta
    # down for hours went unreported. Now the run fails, so the outage shows as a failed Job outside Alerta.
    kill "${SINK_PID}" 2>/dev/null || true
    wait "${SINK_PID}" 2>/dev/null || true
    run -1 --separate-stderr run_script watchdog.sh
    # shellcheck disable=SC2154  # stderr is assigned by run --separate-stderr
    [[ "${stderr}" == *"alerta unreachable"* ]]
    [[ "${stderr}" == *"CRITICAL: alerta did not accept"* ]]
    [[ "${output}" == *"[normal] mqtt-bridge/BridgeHealth"* ]]
}

# ---------------------------------------------------------------- a resync of the SHACL alerts

@test "during a resync: a warning that names the resync, the step and its start" {
    running "4/6 trigger a complete re-snapshot"
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    consistency | jq -e '.text == "DEGRADED -- RESYNC IN PROGRESS since 2026-11-19T14:55:50Z, step 4/6 trigger a complete re-snapshot: the SHACL alerts are incomplete until the resync has completed."'
    run ! grep -q '"event":"ValidationConsistency".*"severity":"normal"' "${SINK_LOG}"
}

@test "a resync with a kept inconsistency stays critical as an inconsistency" {
    run_script watchdog.sh >/dev/null
    WATCHDOG_NOW=$(( B + 720 )) run_script watchdog.sh >/dev/null
    running "2/8 stop the validation job and empty its topics"
    export WATCHDOG_NOW=$(( B + 740 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: inconsistent since"* ]]
    consistency | grep -q 'INCONSISTENT'
    # also while the statementset reports no job during the stop
    export MOCK_JOB_ID=""
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: inconsistent since"* ]]
}

@test "the watchdog leaves the marks of a resync as they are" {
    running "3/6 reset Core Services"
    run run_script watchdog.sh
    jq -e '.resync_step == "3/6 reset Core Services" and .resync_since == "1795100150"' "${WORK}/state.json"
    run ! grep -q 'patch configmap.*resync_' "${MOCK_LOG}"
}

@test "marks the resync changes during a run are those it wrote last" {
    running "3/6 reset Core Services"
    # the resync moves on to the next step while the run is in progress
    export MOCK_RESYNC_WRITE='{"resync_step":"4/6 trigger a complete re-snapshot"}'
    run_script watchdog.sh >/dev/null
    jq -e '.resync_step == "4/6 trigger a complete re-snapshot"' "${WORK}/state.json"
    # and removes its marks while another run is in progress
    rm -f "${WORK}/resync.written"
    export MOCK_RESYNC_WRITE='{"resync_since":null,"resync_step":null,"resync_deadline":null,"resync_failed":null}'
    run_script watchdog.sh >/dev/null
    jq -e '[keys[] | select(startswith("resync_"))] | length == 0' "${WORK}/state.json"
}

@test "after the resync removed its marks the watchdog judges again" {
    running "5/6 wait until the re-snapshot is processed"
    run_script watchdog.sh >/dev/null
    resync_marks '{"resync_since":null,"resync_step":null,"resync_deadline":null}'
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "a failed resync is critical, names the step and the command, and stays" {
    running "2/6 close the SHACL alerts"
    resync_marks "$(jq -nc --arg f "$(( B + 180 )) Alerta not reachable through svc/alerta. The SHACL alerts may be incomplete or stale; run make shacl-resync REPLACE=none again." '{resync_failed: $f}')"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: resync failed"* ]]
    consistency | jq -e '.timeout == 0 and .text == "RESYNC FAILED in step 2/6 close the SHACL alerts at 2026-11-19T14:56:20Z: Alerta not reachable through svc/alerta. The SHACL alerts may be incomplete or stale; run make shacl-resync REPLACE=none again."'
    # closed by hand: the next run raises it again
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [ "$(grep -c '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}")" -eq 2 ]
}

@test "a resync still marked as running after its time limit is critical, naming the step" {
    resync_marks "$(jq -nc --arg since $(( B + 100 )) --arg deadline $(( B + 150 )) \
        '{resync_since: $since, resync_step: "5/6 wait until the re-snapshot is processed", resync_deadline: $deadline}')"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: resync failed"* ]]
    consistency | jq -e '.timeout == 0 and (.text | startswith("RESYNC FAILED in step 5/6 wait until the re-snapshot is processed: the resync did not complete in time, its time limit passed at 2026-11-19T14:55:50Z."))'
}

@test "a later resync that completes brings the watchdog's own judgement back" {
    resync_marks "$(jq -nc --arg f "$(( B + 180 )) failed" '{resync_since: "1795100150", resync_step: "3/6 reset Core Services", resync_failed: $f}')"
    run_script watchdog.sh >/dev/null
    consistency | jq -e '.severity == "critical"'
    # the later resync marks itself running, then removes every mark
    running "1/6 mark the validation degraded"
    resync_marks '{"resync_failed":null}'
    WATCHDOG_NOW=$(( B + 260 )) run_script watchdog.sh >/dev/null
    consistency | jq -e '.severity == "warning"'
    resync_marks '{"resync_since":null,"resync_step":null,"resync_deadline":null}'
    export WATCHDOG_NOW=$(( B + 320 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] shacl-validation/ValidationConsistency: consistent"* ]]
}

@test "no job during a resync: the resync is reported, not unknown" {
    running "2/8 stop the validation job and empty its topics"
    export MOCK_JOB_ID=""
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    [[ "${output}" != *"ValidationConsistency: unknown"* ]]
    run ! grep -q '"event":"ValidationConsistency".*"severity":"critical"' "${SINK_LOG}"
}

@test "the refresh comes during a resync: the warning stays and reports the resync" {
    failover $(( B + 300 ))
    WATCHDOG_NOW=$(( B + 320 )) run_script watchdog.sh >/dev/null
    consistency | jq -e '.value | startswith("rebuilding")'
    running "5/8 start the validation job"
    refresh $(( B + 400 )) $(( B + 405 ))
    export WATCHDOG_NOW=$(( B + 420 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    # the refresh is still taken into the watchdog's own state
    jq -e '."entity-table-connector.done" == "1795100405"' "${WORK}/state.json"
}

@test "a refresh overdue during a resync: the resync is reported" {
    WATCHDOG_NOW=$(( B + 300 )) run_script watchdog.sh >/dev/null
    running "2/6 close the SHACL alerts"
    export WATCHDOG_NOW=$(( B + 700 ))
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    [[ "${output}" != *"refresh late"* ]]
}

@test "a resync that marks itself while a run judges is reported, not overwritten by consistent" {
    # the run read its state before the resync's first step
    MOCK_RESYNC_WRITE=$(jq -nc --arg since $(( B + 190 )) --arg deadline $(( B + 5000 )) \
        '{resync_since: $since, resync_step: "1/6 mark the validation degraded", resync_deadline: $deadline}')
    export MOCK_RESYNC_WRITE
    run run_script watchdog.sh
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    [[ "${output}" != *"ValidationConsistency: consistent"* ]]
}

@test "control characters in a mark don't break the alert" {
    running "2/6 close the SHACL alerts"
    resync_marks "$(jq -nc --arg f "$(( B + 180 )) $(printf 'the bulk close answered 500: {\t"x":"a\001b \\\\ c"}')" '{resync_failed: $f}')"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: resync failed"* ]]
    # the sink got it as JSON, without the control characters
    consistency | jq -e '(.text | explode | all(. >= 32 and . != 127)) and (.text | contains("ab"))'
}

# ---------------------------------------------------------------- a job in a restart loop (gh-1405)

# job_is <state> <running since> [<job id>]: the state Flink reports for a job
job_is() {
    printf '{"state":"%s","start-time":%d000,"timestamps":{"RUNNING":%d000,"%s":%d000},"vertices":[{"id":"v1"}]}' "$1" "${B}" "$2" "$1" "$2" > "${WORK}/flink${3:+/$3}/job.json"
}

# failovers [-j <job id>] <time>...: the job failed over then, newest first as Flink lists them; the stack trace
# has the shape Flink 1.20.4 answers with
failovers() {
    local dir="${WORK}/flink" t entries=""
    if [ "$1" = -j ]; then dir="${dir}/$2"; shift 2; fi
    for t in "$@"; do
        entries=$(jq -c --argjson t "${t}000" '[{
            exceptionName: "org.apache.flink.runtime.JobException", timestamp: $t, concurrentExceptions: [],
            stacktrace: "org.apache.flink.runtime.JobException: Recovery is suppressed\n\tat a.B.c(B.java:1)\nCaused by: java.lang.RuntimeException: outer\n\tat d.E.f(E.java:2)\nCaused by: java.lang.ArithmeticException: \"x\\y\" / by zero at \($t)\n\tat g.H.i(H.java:3)\n"
        }] + .' <<<"${entries:-[]}")
    done
    jq -c '{exceptionHistory: {entries: ., truncated: false}}' <<<"${entries:-[]}" > "${dir}/exceptions.json"
}

# restart_loop [<resource>]: the last RestartLoop alert posted for it
restart_loop() {
    grep '"event":"RestartLoop"' "${SINK_LOG}" | grep "\"resource\":\"${1:-shacl-validation}\"" | tail -1
}

watch_at() { WATCHDOG_NOW=$(( B + $1 )) run_script watchdog.sh; }

@test "a job that failed over three times within the window is in a restart loop: critical, with the cause" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    job_is RUNNING $(( B + 1230 ))
    run watch_at 1260
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"[critical] shacl-validation/RestartLoop: 3 restarts in 10 min"* ]]
    restart_loop | jq -e '.timeout == 0 and .severity == "critical"'
    restart_loop | jq -e --arg cause "java.lang.ArithmeticException:  x y  / by zero at $(( B + 1200 ))000" '.text | contains($cause)'
    restart_loop | jq -e '.text | contains("shacl-validation") and contains("failed over 3 times") and (contains("outer") | not) and (contains("H.java") | not)'
}

@test "one or two failovers raise no restart loop, and don't end one" {
    failovers $(( B + 1100 )) $(( B + 1200 ))
    job_is RUNNING $(( B + 1230 ))
    run watch_at 1260
    [ -z "$(restart_loop)" ]
}

@test "a restart loop stays critical while Flink waits between two restarts" {
    # only two failovers are within the last 10 minutes
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 )) $(( B + 1650 )) $(( B + 1700 ))
    job_is RESTARTING $(( B + 1690 ))
    run watch_at 1801
    [[ "${output}" == *"[critical] shacl-validation/RestartLoop"* ]]
    restart_loop | jq -e '.text | contains("RESTARTING")'
}

@test "a job that ended or stays in RESTARTING after a restart loop keeps the alert" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    for state in FAILED RESTARTING; do
        job_is "${state}" $(( B + 1190 ))
        run watch_at 9000
        [[ "${output}" == *"[critical] shacl-validation/RestartLoop"* ]]
        restart_loop | jq -e --arg state "${state}" '.text | contains($state)'
    done
}

@test "a restart loop closes once the job has run for a whole window, not before" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    job_is RUNNING $(( B + 1300 ))
    # 10 minutes after the last failover, but running for less
    run watch_at 1850
    [[ "${output}" == *"[critical] shacl-validation/RestartLoop"* ]]
    run watch_at 1900
    [[ "${output}" == *"[normal] shacl-validation/RestartLoop: running"* ]]
}

@test "a new job in place of a looping one leaves the alert as it is until it has run for the window" {
    failovers
    job_is RUNNING $(( B + 1300 ))
    run watch_at 1500
    [ -z "$(restart_loop)" ]
    run watch_at 1900
    [[ "${output}" == *"[normal] shacl-validation/RestartLoop: running"* ]]
}

@test "a job cancelled or finished on purpose ends its restart loop" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    for state in CANCELED FINISHED; do
        job_is "${state}" $(( B + 1190 ))
        run watch_at 1260
        [[ "${output}" == *"[normal] shacl-validation/RestartLoop: stopped"* ]]
    done
}

@test "a removed statementset or FlinkSessionJob ends the restart loop, an unreadable one doesn't" {
    export MOCK_JOB_ID="" MOCK_CS_JOB_ID="" MOCK_SS_EXISTS=GONE MOCK_CS_EXISTS=GONE
    run watch_at 1260
    [[ "${output}" == *"[normal] shacl-validation/RestartLoop: removed"* ]]
    [[ "${output}" == *"[normal] core-services-job/RestartLoop: removed"* ]]
    for exists in ERROR there; do
        : > "${SINK_LOG}"
        MOCK_SS_EXISTS="${exists}" MOCK_CS_EXISTS="${exists}" run watch_at 1260
        [ -z "$(restart_loop)" ]
        [ -z "$(restart_loop core-services-job)" ]
    done
}

@test "without an answer from Flink no restart loop is posted" {
    rm "${WORK}/flink/job.json"
    run watch_at 1260
    [ -z "$(restart_loop)" ]
    # the job answers, its exceptions don't
    job_is RUNNING $(( B + 1230 ))
    echo '{"errors":["internal"]}' > "${WORK}/flink/exceptions.json"
    run watch_at 1260
    [ -z "$(restart_loop)" ]
}

@test "Core Services in a restart loop is reported on its own" {
    job_is RUNNING $(( B + 1230 )) "${MOCK_CS_JOB_ID}"
    failovers -j "${MOCK_CS_JOB_ID}" $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    run watch_at 1260
    [[ "${output}" == *"[critical] core-services-job/RestartLoop: 3 restarts in 10 min"* ]]
    [[ "${output}" == *"[normal] shacl-validation/RestartLoop: running"* ]]
    [[ "${output}" != *"ValidationConsistency: job restarts"* ]]
}

@test "Flink keeps 16 failovers: a faster loop says at least 16" {
    # shellcheck disable=SC2046  # one argument each
    failovers $(seq $(( B + 1000 )) 10 $(( B + 1150 )))
    job_is RUNNING $(( B + 1155 ))
    run watch_at 1160
    [[ "${output}" == *"[critical] shacl-validation/RestartLoop: at least 16 restarts in 10 min"* ]]
}

@test "the number of failovers and the window are settings" {
    failovers $(( B + 1000 )) $(( B + 2000 ))
    job_is RUNNING $(( B + 2030 ))
    RESTART_LOOP_FAILOVERS=2 RESTART_LOOP_WINDOW=30m run watch_at 2060
    [[ "${output}" == *"[critical] shacl-validation/RestartLoop: 2 restarts in 30 min"* ]]
}

@test "during a restart loop the consistency asks for no refresh, after it the state is rebuilding" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    job_is RUNNING $(( B + 1230 ))
    MOCK_NO_TTL=1 run watch_at 1260
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: job restarts again and again"* ]]
    consistency | jq -e '.text | (contains("RestartLoop")) and (contains("REFRESH") | not) and (contains("restarting kafka-connect") | not)'
    MOCK_NO_TTL=1 run watch_at 1900
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: rebuilding since"* ]]
}

@test "during a restart loop a kept inconsistency and a resync come first" {
    failovers $(( B + 1000 )) $(( B + 1100 )) $(( B + 1200 ))
    job_is RUNNING $(( B + 1230 ))
    running "2/6 start the job"
    MOCK_NO_TTL=1 run watch_at 1260
    [[ "${output}" == *"[warning] shacl-validation/ValidationConsistency: resync in progress"* ]]
    jq -c '. + {latch_reset: "1", latch_at: "2", latch_reason: "kept", latch_deadline: "3"}' "${WORK}/state.json" > "${WORK}/state.new"
    mv "${WORK}/state.new" "${WORK}/state.json"
    MOCK_NO_TTL=1 run watch_at 1260
    [[ "${output}" == *"[critical] shacl-validation/ValidationConsistency: inconsistent since"* ]]
}

# ---------------------------------------------------------------- the MQTT bridge without a Kafka producer (gh-1499)

FAILED_LINE='error: Could not connect Kafka producer: KafkaJSNumberOfRetriesExceeded: connect ECONNREFUSED'
CONNECTED_LINE='info: Kafka SparkplugB metric producer connected: [object Object]'

@test "a ready MQTT bridge that can't connect its Kafka producer is critical" {
    printf '%s\n' "${CONNECTED_LINE}" "${FAILED_LINE}" "info: something else" > "${WORK}/bridge.log"
    run run_script watchdog.sh
    [[ "${output}" == *"[critical] mqtt-bridge/BridgeHealth: no Kafka producer"* ]]
    grep -qE 'logs pod/mqtt-bridge-0 --since=180s' "${MOCK_LOG}"
}

@test "the MQTT bridge is healthy again once its producer is connected" {
    printf '%s\n' "${FAILED_LINE}" "${CONNECTED_LINE}" > "${WORK}/bridge.log"
    run run_script watchdog.sh
    [[ "${output}" == *"[normal] mqtt-bridge/BridgeHealth: 1/1 ready"* ]]
}

@test "without the MQTT bridge's log its health follows the pods" {
    MOCK_BRIDGE_LOG=ERROR run run_script watchdog.sh
    [[ "${output}" == *"[normal] mqtt-bridge/BridgeHealth: 1/1 ready"* ]]
    printf '%s\n' "${FAILED_LINE}" > "${WORK}/bridge.log"
    MOCK_DEPLOY_mqtt_bridge="1 " run run_script watchdog.sh
    [[ "${output}" == *"[critical] mqtt-bridge/BridgeHealth: 0/1 ready"* ]]
}

# ---------------------------------------------------------------- sources that stop reading (gh-1245)

# progress: the last SourceProgress alert posted for the validation
progress() {
    grep '"event":"SourceProgress"' "${SINK_LOG}" | grep '"resource":"shacl-validation"' | tail -1
}

# watch_to <from> <to>: runs in between, as the CronJob makes them, then the one at <to>
watch_to() {
    local at
    for (( at = $1; at < $2; at += 240 )); do watch_at "${at}" >/dev/null; done
    watch_at "$2"
}

@test "records that come after a source read nothing stay unread for longer than the span: critical" {
    # a replay after a restore: the source never reads again (#1245)
    records attributes 0 0 100
    watch_at 1000
    records attributes 0 0 140
    watch_to 1120 1600
    progress | jq -e '.severity == "normal"'
    run watch_to 1240 1740
    [[ "${output}" == *"[critical] shacl-validation/SourceProgress: 1 partition not read"* ]]
    progress | jq -e '.timeout == 0 and (.text | contains("iff.ngsild.attributes partition 0") and contains("nothing") and contains("40 records"))'
}

@test "a new job on a topic with older records has no stall, however long no record comes" {
    records attributes 0 10 100
    watch_at 1000
    run watch_to 1120 4000
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
    run ! grep -q '"event":"SourceProgress".*"severity":"critical"' "${SINK_LOG}"
    # its first record is read: from then on Flink's own position counts
    records attributes 0 10 101
    position attributes 0 100
    run watch_at 9100
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
}

@test "a source whose position stays while records wait is critical with the position, until it reads again" {
    records attributes 0 0 51
    position attributes 0 50
    watch_at 1000
    records attributes 0 0 60
    watch_at 1120
    run watch_to 1240 1740
    [[ "${output}" == *"[critical] shacl-validation/SourceProgress"* ]]
    progress | jq -e '.text | contains("50") and contains("9 records")'
    position attributes 0 55
    run watch_at 1860
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
}

@test "a source that is behind but moving, or behind for less than the span, has no stall" {
    records attributes 0 0 10000
    for at in 1000 1300 1600 1900 2200; do
        position attributes 0 "${at}"
        run watch_at "${at}"
    done
    run watch_at 2600
    run ! grep -q '"event":"SourceProgress".*"severity":"critical"' "${SINK_LOG}"
}

@test "each partition is judged on its own, and records deleted by the retention are not waited for" {
    position attributes 1 9
    records attributes 0 0 1
    position attributes 0 0
    records attributes 1 0 10
    watch_at 1000
    records attributes 0 0 5
    position attributes 0 4
    records attributes 1 0 12
    run watch_to 1120 1800
    [[ "${output}" == *"[critical] shacl-validation/SourceProgress: 1 partition not read"* ]]
    progress | jq -e '.text | contains("partition 1") and (contains("partition 0") | not)'
    records attributes 1 12 12
    run watch_at 1920
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
}

@test "a stall of Core Services is reported on Core Services" {
    position attributes 0 5 "${MOCK_CS_JOB_ID}"
    records attributes 0 0 6
    position attributes 0 5
    watch_at 1000
    records attributes 0 0 9
    position attributes 0 8
    run watch_to 1120 1800
    [[ "${output}" == *"[critical] core-services-job/SourceProgress"* ]]
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
}

@test "a new job starts its positions anew, and so does the watchdog after a pause of its own" {
    records attributes 0 0 100
    watch_at 1000
    records attributes 0 0 140
    MOCK_JOB_ID=new run watch_at 1700
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
    # records came while the watchdog didn't run: the source may be reading them right now
    records attributes 0 0 200
    MOCK_JOB_ID=new run watch_at 9000
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: reading"* ]]
}

@test "offsets or positions that can't be read: a warning names them, and a stall stays as it was" {
    records attributes 0 0 51
    position attributes 0 50
    watch_at 1000
    records attributes 0 0 60
    watch_at 1120
    watch_to 1240 1740
    before=$(grep '"event":"SourceProgress"' "${SINK_LOG}" | grep -c '"resource":"shacl-validation"')
    mv "${OFFSETS_DIR}/end" "${WORK}/end"
    run watch_at 1860
    [[ "${output}" == *"[warning] shacl-validation/SourcesUnknown: offsets not readable"* ]]
    mv "${WORK}/end" "${OFFSETS_DIR}/end"
    touch "${WORK}/flink/metrics-down"
    run watch_at 1980
    [[ "${output}" == *"[warning] shacl-validation/SourcesUnknown: positions not readable"* ]]
    [ "$(grep '"event":"SourceProgress"' "${SINK_LOG}" | grep -c '"resource":"shacl-validation"')" -eq "${before}" ]
    progress | jq -e '.severity == "critical"'
    rm "${WORK}/flink/metrics-down"
    run watch_at 2100
    [[ "${output}" == *"[critical] shacl-validation/SourceProgress"* ]]
    [[ "${output}" == *"[normal] shacl-validation/SourcesUnknown"* ]]
}

@test "a stall ends when its job is stopped or removed on purpose" {
    job_is CANCELED $(( B + 100 ))
    run watch_at 1000
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: stopped"* ]]
    MOCK_JOB_ID="" MOCK_SS_EXISTS=GONE run watch_at 1000
    [[ "${output}" == *"[normal] shacl-validation/SourceProgress: removed"* ]]
}

# ---------------------------------------------------------------- Core Services missing or stopped (gh-1504)

# core_state: the last CoreServicesState alert posted
core_state() {
    grep '"event":"CoreServicesState"' "${SINK_LOG}" | tail -1
}

@test "Core Services runs: CoreServicesState is normal" {
    run watch_at 1000
    [[ "${output}" == *"[normal] core-services-job/CoreServicesState: RUNNING"* ]]
}

@test "without its FlinkSessionJob Core Services is critical at once" {
    MOCK_CS_EXISTS=GONE MOCK_CS_JOB_ID="" run watch_at 1000
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: missing"* ]]
    core_state | jq -e '.text | contains("no alerts")'
}

@test "an unreadable state of the watchdog is no resync: a missing FlinkSessionJob is still critical" {
    rm "${WORK}/state.json"
    MOCK_CS_EXISTS=GONE MOCK_CS_JOB_ID="" run watch_at 1000
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: missing"* ]]
}

@test "Core Services stopped, ended or stuck for more than 5 minutes is critical, up to then nothing is posted" {
    for state in CANCELED FAILED FINISHED SUSPENDED RESTARTING; do
        : > "${SINK_LOG}"
        job_is "${state}" $(( B + 1000 )) "${MOCK_CS_JOB_ID}"
        run watch_at 1290
        [ -z "$(core_state)" ]
        run watch_at 1310
        [[ "${output}" == *"[critical] core-services-job/CoreServicesState: ${state}"* ]]
    done
}

@test "a FlinkSessionJob that never got a job is critical after 5 minutes" {
    export MOCK_CS_JOB_ID="" MOCK_CS_CREATED=$(( B + 1000 ))
    run watch_at 1290
    [ -z "$(core_state)" ]
    run watch_at 1310
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: no job"* ]]
}

@test "a job of Core Services that Flink doesn't know is critical, but not right after a JobManager start" {
    rm "${WORK}/flink/${MOCK_CS_JOB_ID}/job.json"
    MOCK_JM_STARTED=$(( B + 1000 )) run watch_at 1290
    [ -z "$(core_state)" ]
    MOCK_JM=ERROR run watch_at 1310
    [ -z "$(core_state)" ]
    MOCK_JM_STARTED=$(( B + 1000 )) run watch_at 1310
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: unknown to Flink"* ]]
}

@test "during a resync Core Services may be stopped, after a failed one not" {
    job_is CANCELED $(( B + 160 )) "${MOCK_CS_JOB_ID}"
    running "3/6 reset Core Services"
    run watch_at 1000
    [ -z "$(core_state)" ]
    # its time limit has passed
    run watch_at 6000
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: CANCELED"* ]]
    resync_marks '{"resync_since":null,"resync_failed":"1795100200 it broke"}'
    run watch_at 1000
    [[ "${output}" == *"[critical] core-services-job/CoreServicesState: CANCELED"* ]]
}

@test "without an answer from Kubernetes or Flink no CoreServicesState is posted" {
    MOCK_CS_EXISTS=ERROR MOCK_CS_JOB_ID="" run watch_at 1000
    [ -z "$(core_state)" ]
    FLINK_PORT=1 run watch_at 1000
    [ -z "$(core_state)" ]
}
