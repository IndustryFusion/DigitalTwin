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

# The kafka-connect restart cron re-feeds Flink state before it expires, so
# its threshold MUST follow the deployed table.exec.state.ttl -- a hardcoded
# copy is exactly how the two drifted apart and validations went silent
# between resyncs. Without a state TTL it restarts kafka-connect only when the
# validation job emptied its state after the newest Connect pod was created,
# or a connector of the validation does not run. These tests run the script
# from the helm template against a mocked kubectl and a local HTTP server
# standing in for the Flink REST API (so the /dev/tcp transport is exercised),
# so pod ages and job starts are fabricated and nothing waits ttl/2.
# (To trigger the real cron on a cluster without waiting for its schedule:
#  kubectl create job --from=cronjob/kafka-connect-restart <name> -n iff)

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

load in_image

TEMPLATE="${BATS_TEST_DIRNAME}/../../helm/charts/kafka/templates/connect-restarter.yaml"

setup() {
    WORK="$(mktemp -d)"
    export WORK
    mkdir -p "${WORK}/bin"
    export MOCK_LOG="${WORK}/kubectl.log"
    : > "${MOCK_LOG}"

    # Extract data."my-script.sh" from the ConfigMap (the 4-space indented
    # block) and render the helm placeholders like the chart would.
    awk '/my-script.sh: \|/{grab=1; next} grab && /^---/{grab=0} grab {sub(/^    /, ""); print}' \
        "${TEMPLATE}" \
      | sed -e 's/{{\.Release\.Namespace}}/iff/g' \
            -e 's/{{ \.Values\.flink\.ttl }}/3600 s/g' \
        > "${WORK}/restarter.sh"

    # kubectl mock: statementset TTL, pod list and ages come from env vars;
    # every delete is recorded instead of executed.
    cat > "${WORK}/bin/kubectl" <<'EOF'
#!/bin/bash
echo "$*" >> "${MOCK_LOG}"
case "$*" in
    *"get beamsqlstatementsets"*)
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
    *"get pods"*"component=jobmanager"*)
        [ -n "${MOCK_JM_STARTED_AGO}" ] && date -u -d "@$(( RESTARTER_NOW - MOCK_JM_STARTED_AGO ))" +%Y-%m-%dT%H:%M:%SZ
        ;;
    *"get pods"*"creationTimestamp"*)
        [ "${MOCK_CONNECT_CREATED_AGO}" = "ERROR" ] && exit 1
        [ -n "${MOCK_CONNECT_CREATED_AGO}" ] && date -u -d "@$(( RESTARTER_NOW - MOCK_CONNECT_CREATED_AGO ))" +%Y-%m-%dT%H:%M:%SZ
        ;;
    *"get pods"*)
        printf '%s' "${MOCK_PODS}"
        ;;
    *"get kafkaconnectors"*)
        [[ "$*" =~ get\ kafkaconnectors\ ([a-z-]+) ]] || exit 1
        var="MOCK_CONNECTOR_${BASH_REMATCH[1]//-/_}"
        read -r connector task <<<"${!var:-RUNNING RUNNING}"
        printf '{"status":{"connectorStatus":{"connector":{"state":"%s"},"tasks":[{"id":0,"state":"%s"}]}}}' "${connector}" "${task}"
        ;;
    *"get pod "*)
        date -u -d "@$(( RESTARTER_NOW - MOCK_POD_AGE_S ))" +%Y-%m-%dT%H:%M:%SZ
        ;;
    *"delete pod"*)
        echo "DELETE $*" >> "${MOCK_LOG}"
        ;;
esac
exit 0
EOF
    chmod +x "${WORK}/bin/kubectl"
    export PATH="${WORK}/bin:${PATH}"
    # One clock for the whole test: the restarter takes its "now" from
    # RESTARTER_NOW, and every time the mocks and helpers fabricate is derived
    # from it, so a second boundary between two reads cannot shift a result
    # (gh-1297).
    RESTARTER_NOW=$(date +%s)
    export RESTARTER_NOW
    export MOCK_PODS="kafka-connect-connect-0"
    export MOCK_POD_AGE_S=100000
    # without a state ttl: the newest Connect pod is 3000 s old
    export MOCK_CONNECT_CREATED_AGO=3000
    # Flink REST: answers a GET of /jobs/overview and /jobs/<id>/{checkpoints,
    # exceptions} from ${WORK}/flink/*.json; started by start_flink only.
    mkdir -p "${WORK}/flink"
    cat > "${WORK}/flink.py" <<'EOF'
import http.server
import os
import sys

FLINK = sys.argv[1]
DEFAULTS = {'exceptions': b'{"exceptionHistory":{"entries":[]}}',
            'checkpoints': b'{"counts":{"completed":0,"restored":0},"latest":{}}'}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?')[0]
        kind = path.rstrip('/').rsplit('/', 1)[-1]
        name = os.path.join(FLINK, kind + '.json')
        if os.path.exists(name):
            body = open(name, 'rb').read()
        elif kind in DEFAULTS:
            body = DEFAULTS[kind]
        else:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
with open(sys.argv[2], 'w') as f:
    f.write(str(server.server_address[1]))
server.serve_forever()
EOF
    export FLINK_HOST=127.0.0.1
    # nothing listens there until start_flink
    export FLINK_PORT=1
}

teardown() {
    if [ -n "${FLINK_PID:-}" ]; then kill "${FLINK_PID}" 2>/dev/null || true; fi
    rm -rf "${WORK}"
}

# start_flink: the Flink REST stand-in, answering at FLINK_HOST:FLINK_PORT
start_flink() {
    python3 "${WORK}/flink.py" "${WORK}/flink" "${WORK}/flink.port" &
    FLINK_PID=$!
    for _ in $(seq 1 50); do
        [ -s "${WORK}/flink.port" ] && break
        sleep 0.1
    done
    FLINK_PORT="$(cat "${WORK}/flink.port")"
    export FLINK_PORT
}

# job <started s ago> [<state> [<tasks running> <tasks total>]]: the
# validation job in /jobs/overview, beside another job
job() {
    local start=$(( (RESTARTER_NOW - $1) * 1000 ))
    printf '{"jobs":[{"jid":"0123abcd","name":"iff/core-services","state":"RUNNING","start-time":%d,"tasks":{"running":1,"total":1}},{"jid":"5ca51a5f","name":"iff/shacl-validation","state":"%s","start-time":%d,"tasks":{"running":%d,"total":%d}}]}' \
        $(( (RESTARTER_NOW - 1) * 1000 )) "${2:-RUNNING}" "${start}" "${3:-4}" "${4:-4}" > "${WORK}/flink/overview.json"
}

@test "threshold is ttl/2 minus the safety net (ttl 600 -> 240s)" {
    MOCK_TTL="600 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"deployed ttl 600s -> restart pods older than 240s (safety 60s)"* ]]
}

@test "safety net grows with the ttl (ttl 10000 -> 4900s, safety 100s)" {
    MOCK_TTL="10000 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"restart pods older than 4900s (safety 100s)"* ]]
}

@test "minute-valued ttl is parsed (10m -> 240s)" {
    MOCK_TTL="10m" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"deployed ttl 600s -> restart pods older than 240s"* ]]
}

@test "a tiny ttl floors the threshold at 60s instead of going negative" {
    MOCK_TTL="100 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"restart pods older than 60s"* ]]
}

@test "an unreadable statementset falls back to the helm value" {
    MOCK_TTL="" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"falling back to helm value 3600 s"* ]]
    [[ "${output}" == *"restart pods older than 1740s"* ]]
}

@test "a pod younger than the threshold is left alone" {
    export MOCK_POD_AGE_S=100
    MOCK_TTL="600 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"Nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "a pod older than the threshold is restarted via the label selector" {
    export MOCK_POD_AGE_S=1000
    MOCK_TTL="600 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"deleting pod"* ]]
    grep -q "DELETE delete pod -n iff -l app.kubernetes.io/instance=kafka-connect --wait=false" "${MOCK_LOG}"
}

@test "without a state ttl and without Flink nothing is restarted" {
    export MOCK_POD_AGE_S=100000
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"has no state ttl"* ]]
    [[ "${output}" == *"Flink does not answer at 127.0.0.1:1, the job is not judged, nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a job started after the newest Connect pod restarts kafka-connect" {
    start_flink
    job 600
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"restarting kafka-connect: the job 5ca51a5f started 2400s after the newest kafka-connect pod was created"* ]]
    grep -q "DELETE delete pod -n iff -l app.kubernetes.io/instance=kafka-connect --wait=false" "${MOCK_LOG}"
}

@test "without a state ttl a job older than the newest Connect pod restarts nothing" {
    start_flink
    job 5000
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"kept its state since the newest kafka-connect pod was created, nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a job started within the grace after the Connect pod restarts nothing" {
    start_flink
    job 2950
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a job just started or not running all its tasks is waited for" {
    start_flink
    job 20
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"waiting until it runs with all its tasks for 60s"* ]]
    job 600 RUNNING 3 4
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"waiting until it runs with all its tasks"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a job that is not RUNNING is not judged" {
    start_flink
    job 600 RESTARTING
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"no RUNNING job iff/shacl-validation, nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a failover without a checkpoint restarts kafka-connect" {
    start_flink
    job 5000
    printf '{"exceptionHistory":{"entries":[{"timestamp":%d000}]}}' $(( RESTARTER_NOW - 300 )) > "${WORK}/flink/exceptions.json"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"restarting kafka-connect: the job 5ca51a5f failed over without a checkpoint"* ]]
    grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a job in a restart loop restarts nothing, and after it kafka-connect again (gh-1405)" {
    start_flink
    job 5000
    local at='{"exceptionHistory":{"entries":[{"timestamp":%d000},{"timestamp":%d000},{"timestamp":%d000}]}}'
    # shellcheck disable=SC2059  # the format is the test's own
    printf "${at}" $(( RESTARTER_NOW - 100 )) $(( RESTARTER_NOW - 300 )) $(( RESTARTER_NOW - 500 )) > "${WORK}/flink/exceptions.json"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"the job 5ca51a5f restarts again and again (3 failovers within 600s)"*"nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
    # shellcheck disable=SC2059
    printf "${at}" $(( RESTARTER_NOW - 700 )) $(( RESTARTER_NOW - 900 )) $(( RESTARTER_NOW - 1100 )) > "${WORK}/flink/exceptions.json"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"restarting kafka-connect: the job 5ca51a5f failed over without a checkpoint"* ]]
    grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a failover restored from a checkpoint restarts nothing" {
    start_flink
    job 5000
    printf '{"exceptionHistory":{"entries":[{"timestamp":%d000}]}}' $(( RESTARTER_NOW - 300 )) > "${WORK}/flink/exceptions.json"
    printf '{"counts":{"completed":3,"restored":1},"latest":{"restored":{"restore_timestamp":%d000}}}' $(( RESTARTER_NOW - 290 )) > "${WORK}/flink/checkpoints.json"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a JobManager restart without a checkpoint restarts kafka-connect" {
    start_flink
    job 5000
    MOCK_JM_STARTED_AGO=400 MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"restarting kafka-connect: the JobManager restarted and relaunched the job 5ca51a5f without a checkpoint"* ]]
    grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a FAILED connector restarts kafka-connect, also without Flink" {
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"restarting kafka-connect: KafkaConnector rdf-table-connector is not running (connector and tasks: RUNNING FAILED)"* ]]
    grep -q "DELETE delete pod -n iff -l app.kubernetes.io/instance=kafka-connect --wait=false" "${MOCK_LOG}"
}

@test "without a state ttl an UNASSIGNED connector restarts kafka-connect" {
    start_flink
    job 5000
    export MOCK_CONNECTOR_entity_table_connector="UNASSIGNED UNASSIGNED"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"KafkaConnector entity-table-connector is not running"* ]]
    grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl a failed connector of a young Connect pod is left to start" {
    start_flink
    job 5000
    export MOCK_CONNECT_CREATED_AGO=100
    export MOCK_CONNECTOR_rdf_table_connector="FAILED FAILED"
    MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "without a state ttl unreadable or missing Connect pods restart nothing" {
    start_flink
    job 600
    MOCK_CONNECT_CREATED_AGO=ERROR MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"kafka-connect pods not readable, nothing to do"* ]]
    MOCK_CONNECT_CREATED_AGO="" MOCK_NO_TTL=1 run run_script restarter.sh
    [[ "${output}" == *"no kafka-connect pod, nothing to restart"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
}

@test "with a state ttl neither a new job nor a failed connector restarts a young pod" {
    start_flink
    job 10
    export MOCK_POD_AGE_S=100
    export MOCK_CONNECTOR_rdf_table_connector="RUNNING FAILED"
    MOCK_TTL="600 s" run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"Nothing to do"* ]]
    run ! grep -q "DELETE" "${MOCK_LOG}"
    run ! grep -q "kafkaconnectors" "${MOCK_LOG}"
}

# clock_moves_on: from now on, every read of the current time is one second
# later than the read before, as if a second boundary fell between any two
# reads (gh-1297). Converting a given time (date -d @<epoch>, a timestamp)
# is unchanged.
clock_moves_on() {
    cat > "${WORK}/bin/date" <<'SHIM'
#!/bin/bash
# /usr/bin on a runner, /bin in the image
real_date() { PATH=/usr/bin:/bin command date "$@"; }
calls=$(cat "${WORK}/date.calls" 2>/dev/null || echo 0)
args=("$@")
for i in "${!args[@]}"; do
    if [ "${args[$i]}" = "-d" ]; then
        if [[ "${args[$((i + 1))]}" =~ ^-([0-9]+)\ seconds$ ]]; then
            echo $(( calls + 1 )) > "${WORK}/date.calls"
            args[$((i + 1))]="@$(( $(real_date +%s) + calls - BASH_REMATCH[1] ))"
        fi
        real_date "${args[@]}"
        exit
    fi
done
echo $(( calls + 1 )) > "${WORK}/date.calls"
real_date -d "@$(( $(real_date +%s) + calls ))" "$@"
SHIM
    chmod +x "${WORK}/bin/date"
}

@test "a second boundary between the reads of the clock does not change how long after the Connect pod the job started" {
    clock_moves_on
    start_flink
    job 600
    MOCK_NO_TTL=1 run run_script restarter.sh
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"restarting kafka-connect: the job 5ca51a5f started 2400s after the newest kafka-connect pod was created"* ]]
}

@test "the clock that moves on does move on between two reads" {
    clock_moves_on
    first=$(date +%s)
    second=$(date +%s)
    [ "${second}" -gt "${first}" ]
    [ "$(date -u -d "@0" +%s)" -eq 0 ]
}
