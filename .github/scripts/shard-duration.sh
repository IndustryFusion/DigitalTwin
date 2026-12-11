#!/bin/bash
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
# How long a K8s e2e shard took, against its job limit (#1207). The shard's
# steps mark where they end; the last step reports the shard's duration and
# its phases in the job summary, and flags a shard above the warning
# threshold as a warning, without failing it.
#
#   shard-duration.sh mark <phase>     the phase ended now
#   shard-duration.sh report <shard>   the summary, and a warning when slow
#
# The first mark is the shard's start. The report ends the last phase now.
#
#   SHARD_MARKS          the marks file (default $RUNNER_TEMP/shard-marks)
#   SHARD_LIMIT_MINUTES  the job's timeout-minutes (default 120)
#   SHARD_WARN_MINUTES   the warning threshold (default 100)
#   GITHUB_STEP_SUMMARY  where the summary goes (default: standard output)
#   SHARD_NOW            the time in seconds since the epoch (tests)
set -euo pipefail

MARKS=${SHARD_MARKS:-${RUNNER_TEMP:-/tmp}/shard-marks}
LIMIT=${SHARD_LIMIT_MINUTES:-120}
WARN=${SHARD_WARN_MINUTES:-100}

now() { echo "${SHARD_NOW:-$(date +%s)}"; }

minutes() {  # minutes <seconds>: one decimal
    awk -v s="$1" 'BEGIN { printf "%.1f", s / 60 }'
}

case "${1:-}" in
mark)
    [ -n "${2:-}" ] || { echo "usage: $0 mark <phase>" >&2; exit 2; }
    echo "$(now) ${*:2}" >> "${MARKS}"
    ;;
report)
    [ -n "${2:-}" ] || { echo "usage: $0 report <shard>" >&2; exit 2; }
    shard=$2
    if [ ! -s "${MARKS}" ]; then
        echo "::warning title=e2e (${shard})::no start mark, the duration is unknown"
        exit 0
    fi
    end=$(now)
    read -r start _ < "${MARKS}"
    total=$(( end - start ))
    {
        echo "### e2e (${shard}): $(minutes "${total}") of ${LIMIT} minutes"
        echo
        # A slow runner shows as every phase slower at once: its CPU says why.
        echo "Runner: $(nproc) CPUs, $(grep -m1 '^model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ *//' || true)"
        echo
        echo "| Phase | Minutes |"
        echo "|---|---|"
        prev=${start}
        tail -n +2 "${MARKS}" | while read -r at phase; do
            echo "| ${phase} | $(minutes $(( at - prev ))) |"
            prev=${at}
        done
        last=$(tail -n 1 "${MARKS}" | cut -d' ' -f1)
        echo "| rest, until this report | $(minutes $(( end - last ))) |"
    } >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"
    if [ "${total}" -ge $(( WARN * 60 )) ]; then
        echo "::warning title=e2e (${shard}) is slow::$(minutes "${total}") of ${LIMIT} minutes, above the warning threshold of ${WARN} (#1207)"
    fi
    ;;
*)
    echo "usage: $0 mark <phase> | report <shard>" >&2
    exit 2
    ;;
esac
