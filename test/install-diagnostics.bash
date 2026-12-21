#!/usr/bin/env bash
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# What install-platform.sh prints when a helmfile apply or sync fails: helm
# names only "failed post-install: timed out waiting for the condition", and
# the hook Jobs it waited for (kms-deployer's policy-wait and build-key, a
# realm import, ...) are left behind with their reason (#1604).

# The CI logs of this public repository are public, so nothing printed here
# may carry a secret value: no `describe` (it prints environment variables
# set as literal values, of pods and of a Job's pod template) and no `-o yaml`.
# Of a Job that has not succeeded it prints the conditions and its pods'
# container states (jsonpath), and the logs only of the platform's hook Jobs
# named in DIAGNOSE_LOG_JOBS, which print their own status lines and no
# credential: kms-deployer's policy-wait prints the dry run's answer,
# build-key its steps; the tokens they use are mounted files.
DIAGNOSE_LOG_JOBS="${DIAGNOSE_LOG_JOBS:-kms-deployer-policy-wait kms-deployer-build-key}"

# job_status <namespace> <job>: the Job's conditions, its pods' container states
# (jsonpath), and its logs if it is named in DIAGNOSE_LOG_JOBS. Never fails.
job_status() {
    local ns=$1 job=$2
    echo "=== Job ${job}"
    kubectl -n "${ns}" get job "${job}" \
        -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.reason}: {.message}{"\n"}{end}' 2>&1 || true
    echo "--- its pods: phase, and per container its state, reason and message"
    kubectl -n "${ns}" get pods -l "job-name=${job}" \
        -o jsonpath='{range .items[*]}{.metadata.name} {.status.phase}{"\n"}{range .status.initContainerStatuses[*]}  init {.name}: {.state} last {.lastState}{"\n"}{end}{range .status.containerStatuses[*]}  {.name}: {.state} last {.lastState}{"\n"}{end}{end}' 2>&1 || true
    case " ${DIAGNOSE_LOG_JOBS} " in
        *" ${job} "*)
            echo "--- its logs"
            kubectl -n "${ns}" logs -l "job-name=${job}" --all-containers --prefix --tail=200 2>&1 || true
            ;;
    esac
}

newest_events() {  # newest_events <namespace>
    echo "=== the newest events of namespace $1"
    kubectl -n "$1" get events --sort-by=.lastTimestamp 2>&1 | tail -n 50 || true
}

# helm_failure_diagnostics <namespace>: every Job of the namespace that has not
# succeeded, with its conditions and its pods' states, the logs of the hook
# Jobs above, then the newest events. It reads only, and never fails.
helm_failure_diagnostics() {
    local ns=$1 job succeeded
    echo "=== helmfile failed: the Jobs of namespace ${ns} that have not succeeded"
    kubectl -n "${ns}" get jobs -o wide 2>&1 || true
    while read -r job succeeded; do
        [ -n "${job}" ] || continue
        case "${succeeded}" in
            ''|'<none>'|0) ;;
            *) continue ;;
        esac
        job_status "${ns}" "${job}"
    done < <(kubectl -n "${ns}" get jobs --no-headers \
                 -o custom-columns=NAME:.metadata.name,SUCCEEDED:.status.succeeded 2>/dev/null || true)
    newest_events "${ns}"
}

# job_failure_diagnostics <namespace> <job>: one Job that a test waited for in
# vain (#1621), with its logs, then the newest events. Only for a Job whose own
# log holds no credential. It reads only, and never fails.
job_failure_diagnostics() {
    echo "=== the Job $2 did not complete"
    DIAGNOSE_LOG_JOBS="$2" job_status "$1" "$2"
    newest_events "$1"
}
