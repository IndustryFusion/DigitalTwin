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
# Reads of the last records of a Kafka topic (#1200).
#
# `kafkacat -o -<n>` asks for the offset n before the end. When retention has
# moved the topic's start past that offset, librdkafka resets it by
# auto.offset.reset, which kafkacat leaves at the end: with -e the read ends
# at once, empty, with status 0. A long-lived topic hits this often (on k3d,
# iff.alerts.bulk kept 3,113 of its 1,229,035 records), and so does a CI run
# of more than an hour. kafka_tail falls back to the earliest record the topic
# still holds, so it reads what is there.

: "${KAFKA_BOOTSTRAP:=my-cluster-kafka-bootstrap:9092}"
: "${KAFKA_TAIL_TIMEOUT:=30}"   # seconds; timeout(1) can't run a shell function

# kafka_tail <topic> <n> [kafkacat options...]: the last n records of the
# topic, or every record it holds when it holds fewer; to its end (-e),
# within KAFKA_TAIL_TIMEOUT seconds.
kafka_tail() {
    local topic=$1 n=$2
    shift 2
    timeout "${KAFKA_TAIL_TIMEOUT}" kafkacat -C -t "${topic}" -b "${KAFKA_BOOTSTRAP}" -o "-${n}" -e \
        -X auto.offset.reset=earliest "$@"
}

# What a case sent has to be waited for, not slept for (#1223, #1231). A case
# notes where the topic ends before it sends, and then reads from there until
# its records have arrived:
#
#   from=$(kafka_end iff.ngsild.attributes)
#   ... send ...
#   kafka_wait iff.ngsild.attributes "${from}" 1 '.entityId == "x"' > file
#
# No consumer has to be connected before the request, and none is left over.
: "${KAFKA_WAIT_TIMEOUT:=60}"   # seconds
: "${KAFKA_WAIT_INTERVAL:=1}"

# kafka_end <topic>: the offset of the next record. One partition, as the
# topics of the platform have.
kafka_end() {
    local end
    end=$(timeout "${KAFKA_TAIL_TIMEOUT}" kafkacat -Q -b "${KAFKA_BOOTSTRAP}" -t "$1:0:-1" | sed -n 's/.* offset \([0-9][0-9]*\)$/\1/p')
    [ -n "${end}" ] || { echo "no end offset of topic $1" >&2; return 1; }
    echo "${end}"
}

# kafka_since <topic> <offset> [kafkacat option]...: the records from that offset to the end, as they are.
kafka_since() {
    local topic=$1 offset=$2
    shift 2
    timeout "${KAFKA_TAIL_TIMEOUT}" kafkacat -C -q -t "${topic}" -p 0 -b "${KAFKA_BOOTSTRAP}" -o "${offset}" -e "$@"
}

# kafka_wait <topic> <offset> <number> [jq condition]: waits until that many
# JSON records after the offset meet the condition, and prints all that do. On
# a time-out it says what the topic holds, and fails.
kafka_wait() {
    local topic=$1 offset=$2 number=$3 condition=${4:-true} records found count=0 end=$((SECONDS + KAFKA_WAIT_TIMEOUT))
    while :; do
        if records=$(kafka_since "${topic}" "${offset}"); then
            found=$(jq -cR "fromjson? | objects | select(${condition})" <<<"${records}") || return 1
            count=$(grep -c . <<<"${found}") || true
            [ "${count}" -lt "${number}" ] || { printf '%s\n' "${found}"; return 0; }
        fi
        [ "${SECONDS}" -lt "${end}" ] || break
        sleep "${KAFKA_WAIT_INTERVAL}"
    done
    {
        echo "${topic}: ${count} of ${number} records with ${condition} within ${KAFKA_WAIT_TIMEOUT} s. Since offset ${offset} it holds:"
        tail -n 20 <<<"${records:-nothing}" | cut -c1-400
    } >&2
    return 1
}
