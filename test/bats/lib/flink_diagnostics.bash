#!/usr/bin/env bash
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
# Why a Flink job failed over, for the diagnostics after a failed test: the
# TaskManagers Flink knows, the exceptions of every job that hasn't ended, the
# TaskManager pods' states, the events about them, and the JobManager's lines
# about lost TaskManagers. In nightly 51520405757 a TaskManager was replaced
# and the validation job failed over, and the log couldn't say why.
#
# The CI logs are public: only states, names, reasons and exception messages
# are printed. No `describe` and no YAML or JSON of pods (they carry
# environment values); the JobManager's log is filtered to the lines about
# TaskManagers, and lines naming a password, secret or token are dropped.
# Everything taken from Flink or the events passes flink_diag_redact first: a
# job's exception can quote its connector options, which hold the database's
# and Kafka's credentials.

# flink_diag_redact: stdin to stdout, with the values of what looks like a
# secret replaced by ***, the keys kept. The patterns of XANA-AI-PDT's
# backend/app/redact.py: a Kafka client's sasl.jaas.config to the end of its
# line, a password in a URL, user in a JDBC URL, key=value and key: value with
# a secret's name (also Flink's 'key' = 'value'), JWTs and authorization headers.
flink_diag_redact() {
    local name='[A-Za-z0-9_.-]*(password|passwd|pwd|secret|token|api[_.-]?key|access[_.-]?key|credentials?)[A-Za-z0-9_.-]*'
    sed -E \
        -e "s/(sasl\.jaas\.config['\"]?[[:space:]]*[=:][[:space:]]*).*/\1***/I" \
        -e "s#([A-Za-z][A-Za-z0-9+.-]*://[^/[:space:]:@]*:)[^@[:space:]/]+@#\1***@#g" \
        -e "s/(jdbc:[^[:space:]]*[?;&](user|username)=)[^[:space:];&]+/\1***/Ig" \
        -e "s/('${name}'[[:space:]]*=[[:space:]]*)'[^']*'/\1'***'/Ig" \
        -e "s/(${name})([[:space:]]*[=:][[:space:]]*)(\"[^\"]*\"|'[^']*'|[^[:space:],;&\"')}]+)/\1\3***/Ig" \
        -e "s/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]*)?/***/g" \
        -e "s#(Bearer|Basic|Key)[[:space:]]+[A-Za-z0-9_.~+/=-]{4,}#\1 ***#g"
}

# flink_failure_diagnostics <namespace>: writes to fd 3, reads only, never fails.
flink_failure_diagnostics() {
    local ns=$1 jm overview jid
    _fd_k() { timeout "${FLINK_DIAGNOSTICS_LIMIT:-30}" kubectl -n "${ns}" "$@"; }
    _fd_rest() { _fd_k exec "${jm}" -c flink-main-container -- curl -s -m 10 "http://localhost:8081$1" 2>/dev/null; }

    echo "#   Flink TaskManager pods: phase, created, per container restarts, state and last state" >&3
    _fd_k get pods -l component=taskmanager \
        -o jsonpath='{range .items[*]}{.metadata.name} {.status.phase} created {.metadata.creationTimestamp}{"\n"}{range .status.containerStatuses[*]}  {.name}: restarts {.restartCount} state {.state} last {.lastState}{"\n"}{end}{end}' \
        2>&1 | sed 's/^/#     /' >&3 || true

    echo "#   events about Flink's pods (newest last):" >&3
    _fd_k get events --sort-by=.lastTimestamp \
        -o custom-columns='TIME:.lastTimestamp,TYPE:.type,REASON:.reason,OBJECT:.involvedObject.name,MESSAGE:.message' \
        2>/dev/null | grep -E 'taskmanager|flink-deployment' | tail -n 20 | flink_diag_redact | cut -c1-250 | sed 's/^/#     /' >&3 || true

    jm=$(_fd_k get pods -l component=jobmanager -o jsonpath='{.items[0].metadata.name}' 2>/dev/null) || jm=""
    if [ -z "${jm}" ]; then
        echo "#   no JobManager pod" >&3
        return 0
    fi

    echo "#   TaskManagers Flink knows: id, slots free/total, ms since the last heartbeat" >&3
    _fd_rest /taskmanagers \
        | jq -r '.taskmanagers[]? | "#     \(.id) \(.freeSlots)/\(.slotsNumber) \(.timeSinceLastHeartbeat)"' >&3 2>/dev/null || true

    overview=$(_fd_rest /jobs/overview) || overview=""
    for jid in $(jq -r '.jobs[]? | select(.state != "FINISHED" and .state != "CANCELED") | .jid' <<<"${overview}" 2>/dev/null); do
        echo "#   exceptions of job ${jid} ($(jq -r --arg j "${jid}" '.jobs[] | select(.jid == $j) | "\(.name) \(.state)"' <<<"${overview}")):" >&3
        _fd_rest "/jobs/${jid}/exceptions?maxExceptions=5" | jq -r '
            (.exceptionHistory.entries // [])[]
            | "#     \(.timestamp / 1000 | floor | todate) \(.exceptionName // "?") in \(.taskName // "the job") on \(.endpoint // .location // "?") (TaskManager \(.taskManagerId // "?")): \((.stacktrace // "") | split("\n")[0])"' \
            2>/dev/null | flink_diag_redact | cut -c1-300 >&3 || true
    done

    echo "#   the JobManager's lines about TaskManagers:" >&3
    _fd_k logs "pod/${jm}" -c flink-main-container --tail=20000 2>/dev/null \
        | grep -E 'TaskManager|TaskExecutor|[Hh]eartbeat' | grep -i -E 'lost|disconnect|timed out|no longer reachable|unreachable|closing|terminat|released|failed' \
        | grep -v -i -E 'password|secret|token' | tail -n 20 | flink_diag_redact | cut -c1-300 | sed 's/^/#     /' >&3 || true
}
