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
# What a suite may conclude from the records of verdicts and alerts (openspec
# shacl2flink/validation-state, "The last record of a verdict counts"). A value
# sent again can withdraw a verdict and set it again, when a mini-batch of the
# validation ends between the two. Such a pair is no change; a verdict that
# ends in another state or with another text is one.
#
# Plain functions over files and text, tested with recorded sequences in
# test/bats-unit/verdicts.bats.

# last_verdicts: of the records of a topic on stdin, one per line as
# <key><TAB><value>, the last of each key, sorted. A verdict that was withdrawn
# ("null" or nothing as value) holds no more, like one that never was.
last_verdicts() {
    awk -F'\t' '{ last[$1] = $2 } END { for (k in last) if (last[k] != "" && last[k] != "null") print k "\t" last[k] }' \
        | LC_ALL=C sort
}

# same_verdicts <before> <after>: files of last_verdicts. Prints what differs
# and fails when a verdict or an alert is missing, is new, or has another state
# or text.
same_verdicts() {
    local difference
    difference=$(LC_ALL=C diff "$1" "$2") && return 0
    printf '%s\n' "${difference}" | sed -n 's/^< /lasting change, before: /p; s/^> /lasting change, after:  /p'
    return 1
}

# alert_keeps_text <text>: judges the records of one alert after a change that
# keeps it, on stdin in their order: "ALERT <text>" for a raise, "CLEAR" for a
# tombstone. Accepted: no record, raises with the same text, and a clear that
# is followed by such a raise. Says why it refuses.
alert_keeps_text() {
    local text=$1 line last=raised
    while IFS= read -r line; do
        case "${line}" in
            CLEAR) last=cleared ;;
            "ALERT ${text}") last=raised ;;
            *) echo "another record than the raise with the same text: ${line}"; return 1 ;;
        esac
    done
    [ "${last}" = raised ] || { echo "the alert stays cleared"; return 1; }
}
