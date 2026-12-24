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
# The diagnostics of the shacl2flink suites say why a Flink job failed over
# (test/bats/lib/flink_diagnostics.bash): against a kubectl stub that answers
# as the platform did when a TaskManager was replaced. No cluster is touched.

# shellcheck disable=SC2016,SC2028  # literal stub text
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
SUITES="${ROOT}/semantic-model/shacl2flink/tests/bats"

setup() {
    BIN="${BATS_TEST_TMPDIR}/bin"
    CALLS="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${BIN}"
    : > "${CALLS}"
    cat > "${BATS_TEST_TMPDIR}/exceptions.json" <<'JSON'
{"root-exception": "x", "exceptionHistory": {"entries": [{"timestamp": 1798106460000,
 "exceptionName": "org.apache.flink.runtime.jobmaster.JobMasterException",
 "stacktrace": "org.apache.flink.runtime.jobmaster.JobMasterException: TaskManager with id tm-2 is no longer reachable.\n\tat org.apache.flink...",
 "taskName": "Source: entities[1]", "endpoint": "10.42.0.31:6122", "taskManagerId": "flink-deployment-taskmanager-1-2"}]}}
JSON
    {
        echo '#!/bin/sh'
        echo "printf 'kubectl %s\\n' \"\$*\" >> '${CALLS}'"
        echo 'case "$*" in'
        echo '  *"get pods -l component=taskmanager"*) echo "flink-deployment-taskmanager-1-3 Running created 2026-12-24T10:00:58Z"; echo "  flink-main-container: restarts 0 state {\"running\":{}} last {}" ;;'
        echo '  *"get events"*) echo "TIME TYPE REASON OBJECT MESSAGE"; echo "2026-12-24T10:00:40Z Warning OOMKilling flink-deployment-taskmanager-1-2 Memory cgroup out of memory"; echo "2026-12-24T10:00:41Z Normal Killing alerta-1 unrelated" ;;'
        echo '  *"get pods -l component=jobmanager"*) printf "flink-deployment-abc" ;;'
        echo '  *"/taskmanagers"*) echo "{\"taskmanagers\":[{\"id\":\"flink-deployment-taskmanager-1-3\",\"slotsNumber\":8,\"freeSlots\":0,\"timeSinceLastHeartbeat\":1200}]}" ;;'
        echo '  *"/jobs/overview"*) echo "{\"jobs\":[{\"jid\":\"231c\",\"name\":\"shacl-validation\",\"state\":\"RUNNING\"},{\"jid\":\"old\",\"name\":\"gone\",\"state\":\"CANCELED\"}]}" ;;'
        echo "  *\"/jobs/231c/exceptions\"*) cat '${BATS_TEST_TMPDIR}/exceptions.json' ;;"
        echo '  *"/jobs/old/exceptions"*) echo "FETCHED-A-CANCELED-JOB" ;;'
        echo '  *"logs pod/flink-deployment-abc"*) echo "10:00:40 INFO Closing TaskExecutor connection flink-deployment-taskmanager-1-2 because: The TaskExecutor is shutting down."; echo "10:00:40 WARN TaskManager tm-2 lost, password=hunter2 timed out"; echo "INFO Loading configuration property: s3.secret-key, SECRET-VALUE" ;;'
        echo 'esac'
    } > "${BIN}/kubectl"
    chmod +x "${BIN}/kubectl"
    export PATH="${BIN}:${PATH}"
}

diagnostics() {
    # shellcheck source=/dev/null
    . "${ROOT}/test/bats/lib/flink_diagnostics.bash"
    flink_failure_diagnostics iff 3>&1
}

@test "a replaced TaskManager: its pod, the OOM event, Flink's exception and the JobManager's line are printed" {
    run -0 diagnostics
    [[ "${output}" == *"flink-deployment-taskmanager-1-3 Running created 2026-12-24T10:00:58Z"* ]]
    [[ "${output}" == *"OOMKilling flink-deployment-taskmanager-1-2 Memory cgroup out of memory"* ]]
    [[ "${output}" != *"unrelated"* ]]
    [[ "${output}" == *"flink-deployment-taskmanager-1-3 0/8 1200"* ]]
    [[ "${output}" == *"exceptions of job 231c (shacl-validation RUNNING):"* ]]
    [[ "${output}" == *"2026-12-24T10:01:00Z org.apache.flink.runtime.jobmaster.JobMasterException in Source: entities[1] on 10.42.0.31:6122 (TaskManager flink-deployment-taskmanager-1-2): org.apache.flink.runtime.jobmaster.JobMasterException: TaskManager with id tm-2 is no longer reachable."* ]]
    [[ "${output}" == *"Closing TaskExecutor connection flink-deployment-taskmanager-1-2"* ]]
}

@test "nothing that can carry a secret is printed, and every call only reads" {
    run -0 diagnostics
    [[ "${output}" != *"hunter2"* ]]
    [[ "${output}" != *"SECRET-VALUE"* ]]
    # the exceptions of an ended job aren't asked for
    [[ "${output}" != *"FETCHED-A-CANCELED-JOB"* ]]
    run ! grep -E 'describe| -o yaml| -o json( |$)|secret' "${CALLS}"
    run ! grep -vE '^kubectl -n iff (get|logs|exec flink-deployment-abc -c flink-main-container -- curl -s -m 10 http://localhost:8081/)' "${CALLS}"
}

@test "without a JobManager it says so and still prints the pods and events" {
    sed -i 's/printf "flink-deployment-abc"/true/' "${BIN}/kubectl"
    run -0 diagnostics
    [[ "${output}" == *"OOMKilling"* ]]
    [[ "${output}" == *"no JobManager pod"* ]]
}

@test "a kubectl that fails everywhere doesn't fail the diagnostics" {
    printf '#!/bin/sh\nexit 1\n' > "${BIN}/kubectl"
    run -0 diagnostics
}

@test "the three shacl2flink suites load it and call it in their diagnostics" {
    for suite in deploy resync unitcode; do
        file="${SUITES}/test-shacl-flink-${suite}/test-shacl-flink-${suite}.bats"
        grep -qx 'load "../../../../../test/bats/lib/flink_diagnostics"' "${file}"
        awk '/^diagnose\(\) \{/,/^\}/' "${file}" | grep -q 'flink_failure_diagnostics "${NAMESPACE}"'
    done
}

redact() {
    # shellcheck source=/dev/null
    . "${ROOT}/test/bats/lib/flink_diagnostics.bash"
    flink_diag_redact
}

@test "planted credentials are redacted in every form the connector options and clients write them, the keys kept" {
    run -0 redact <<'TEXT'
'properties.sasl.jaas.config' = 'org.apache.kafka.common.security.plain.PlainLoginModule required username="u" password="PLANTED-1";'
jdbc:postgresql://acid-cluster:5432/tsdb?user=PLANTED-2&ssl=true
postgres://ngb:PLANTED-3@acid-cluster:5432/ngb
'password' = 'PLANTED-4', 'connector' = 'jdbc'
password=PLANTED-5 next
spring.datasource.password: PLANTED-6
api_key=PLANTED-7, ssl.truststore.password="PLANTED-8"
Authorization: Bearer PLANTED9abcdef
token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.c2lnbmF0dXJl
TEXT
    [[ "${output}" != *PLANTED* ]]
    [[ "${output}" != *eyJ* ]]
    # what isn't a secret stays readable
    [[ "${output}" == *"'properties.sasl.jaas.config' = ***"* ]]
    [[ "${output}" == *"jdbc:postgresql://acid-cluster:5432/tsdb?user=***&ssl=true"* ]]
    [[ "${output}" == *"postgres://ngb:***@acid-cluster:5432/ngb"* ]]
    [[ "${output}" == *"'password' = '***', 'connector' = 'jdbc'"* ]]
    [[ "${output}" == *"password=*** next"* ]]
    [[ "${output}" == *"spring.datasource.password: ***"* ]]
    [[ "${output}" == *"Bearer ***"* ]]
}

@test "a password planted in a job's exception doesn't reach the log, the rest of the exception does" {
    cat > "${BATS_TEST_TMPDIR}/exceptions.json" <<'JSON'
{"exceptionHistory": {"entries": [{"timestamp": 1798106460000, "exceptionName": "org.apache.flink.table.api.ValidationException",
 "stacktrace": "ValidationException: 'password' = 'PLANTED-EXC' is refused by 'connector' = 'jdbc'\n\tat x",
 "taskName": "Source: entities[1]", "endpoint": "10.42.0.31:6122", "taskManagerId": "tm-2"}]}}
JSON
    run -0 diagnostics
    [[ "${output}" != *PLANTED-EXC* ]]
    [[ "${output}" == *"(TaskManager tm-2): ValidationException: 'password' = '***' is refused by 'connector' = 'jdbc'"* ]]
}
