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
# Core Services is down for a while: what was raised meanwhile still reaches
# the operator (openspec contracts/alert-forwarding, "A restart loses no
# waiting alert", #1234).
#
# Needs the platform only, no validation: it writes to iff.alerts.bulk itself.
# The job is stopped for everybody, so nothing else may run beside this file.

DEBUG=${DEBUG:-false}          # true: kubefwd is already up
NAMESPACE=${NAMESPACE:-iff}
load "../lib/kafka"
load "../lib/kubefwd"

BULK_ALERTS_TOPIC=iff.alerts.bulk
ALERTS_TOPIC=iff.alerts
JOB=flinksessionjob/core-services-job
# One id for the file: bats sources it again for every test.
RUN_ID=${OUTAGE_RUN_ID:-$(date +%s)}
RAISED="urn:e2e-outage-raised:${RUN_ID}"
FLICKER="urn:e2e-outage-flicker:${RUN_ID}"
export BATS_TEST_TIMEOUT=${BATS_TEST_TIMEOUT:-900}

job_status() { kubectl -n "${NAMESPACE}" get "${JOB}" -o jsonpath='{.status.jobStatus.state} {.status.jobStatus.jobId}'; }
ask_for() { kubectl -n "${NAMESPACE}" patch "${JOB}" --type merge -p "{\"spec\":{\"job\":{\"state\":\"$1\"}}}" >/dev/null; }

# wait_for_job <pattern of "state id">; a state on the way, such as CANCELLING, isn't the end
wait_for_job() {
    local status
    for _ in $(seq 1 100); do
        status=$(job_status) || status=unknown
        # shellcheck disable=SC2053  # a pattern
        [[ "${status}" == $1 ]] && return 0
        sleep 3
    done
    echo "Core Services is ${status}, expected $1" >&2
    return 1
}

setup_file() {
    export OUTAGE_RUN_ID="${RUN_ID}"
    kubefwd_kafka_start
    wait_for_job 'RUNNING *'
}

teardown_file() {
    ask_for running || true
    wait_for_job 'RUNNING *' || true
    clear_alert "${RAISED}" || true
    kubefwd_kafka_stop
}

alert_key() { printf '{"resource":"%s","event":"E2EOutage","environment":"Development"}' "$1"; }
write() { kafkacat -P -Z -K';' -t "${BULK_ALERTS_TOPIC}" -b "${KAFKA_BOOTSTRAP}"; }
raise() {
    printf '%s;{"resource":"%s","event":"E2EOutage","environment":"Development","service":["SHACL Validator"],"severity":"warning","customer":"customerA","text":"raised while Core Services was down"}\n' \
        "$(alert_key "$1")" "$1" | write
}
clear_alert() { printf '%s;\n' "$(alert_key "$1")" | write; }   # -Z: an empty value is a null one

@test "an alert raised while Core Services is down arrives after its start, one cleared meanwhile doesn't" {
    local from
    ask_for suspended
    wait_for_job '@(FINISHED|CANCELED|SUSPENDED) *'
    echo "# Core Services is down: $(job_status)" >&3
    from=$(kafka_end "${ALERTS_TOPIC}")
    raise "${FLICKER}"
    sleep 2     # longer than the quiet time: it isn't the wait that hides it
    clear_alert "${FLICKER}"
    raise "${RAISED}"
    sleep 5
    run kafka_since "${ALERTS_TOPIC}" "${from}"
    [ "${status}" -eq 0 ]
    [[ "${output}" != *"${RAISED}"* ]]   # really down

    ask_for running
    wait_for_job 'RUNNING *'
    echo "# Core Services is back: $(job_status)" >&3
    kafka_wait "${ALERTS_TOPIC}" "${from}" 1 ".resource == \"${RAISED}\" and .severity == \"warning\""
    # the other one was written before it and has had the same wait
    run kafka_since "${ALERTS_TOPIC}" "${from}"
    [ "${status}" -eq 0 ]
    forwarded=$(grep -F "${FLICKER}" <<<"${output}" | grep -F '"severity":"warning"' || true)
    [ -z "${forwarded}" ] || { echo "forwarded: ${forwarded}"; false; }
}
