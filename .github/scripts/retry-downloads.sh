#!/bin/bash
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
# Runs a command and runs it again only when it failed on a download.
#
#   retry-downloads.sh <attempts> <seconds between attempts> <command> [args...]
#
# GitHub Pages intermittently answers Actions runners with 503, so a step
# that downloads NodeSets and ontologies retries. A failure that is no
# download -- owl2kms refusing a package, a broken model -- fails the same
# way every time and ends the step at once instead of after every attempt.
# A download failed when the output names an HTTP error a server may lift
# (408, 425, 429, 5xx) or a connection that failed or timed out.

set -uo pipefail

DOWNLOAD_ERRORS='HTTP Error (408|425|429|5[0-9][0-9])|urlopen error|RemoteDisconnected|IncompleteRead|Connection (reset|refused|aborted)|[Tt]imed out|Temporary failure in name resolution'

attempts=$1
wait=$2
shift 2
log=$(mktemp)
trap 'rm -f "$log"' EXIT

for ((attempt = 1; ; attempt++)); do
    # The output goes to the log, not through a pipe, and is streamed from there:
    # a process the command leaves running (a test server) keeps the log open,
    # but only the command is waited for. A pipe to tee would stay open with it.
    "$@" > "$log" 2>&1 &
    pid=$!
    tail -n +1 -s 0.2 -f --pid="$pid" "$log"
    wait "$pid"
    status=$?
    if [ "$status" -eq 0 ]; then
        exit 0
    fi
    if ! grep -Eq "$DOWNLOAD_ERRORS" "$log"; then
        echo "retry-downloads: '$*' failed (exit $status), not on a download: not retried" >&2
        exit "$status"
    fi
    if [ "$attempt" -ge "$attempts" ]; then
        echo "retry-downloads: '$*' failed on a download $attempts times" >&2
        exit "$status"
    fi
    echo "retry-downloads: '$*' failed on a download (attempt $attempt of $attempts), retrying in ${wait}s" >&2
    sleep "$wait"
done
