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
# What before.bats and after.bats share: the outage suites' helpers (tokens,
# NGSI-LD, Kafka, the database) and the state before.bats leaves for
# after.bats in ${UPGRADE_STATE}.

# shellcheck source=../bats/test-outages/outage.bash
. "${BATS_TEST_DIRNAME}/../bats/test-outages/outage.bash"

STATE=${UPGRADE_STATE:?the file before.bats writes and after.bats reads}
# used by before.bats and after.bats
export KEPT=urn:upgrade:kept GONE=urn:upgrade:gone LATE=urn:upgrade:late DEVICE=upgrade-device-1

remember() { echo "$1=$2" >> "${STATE}"; }       # remember <name> <value>
recall() { sed -n "s/^$1=//p" "${STATE}" | tail -1; }

entity() { # entity <id> <value>
    jq -cn --arg id "$1" --argjson v "$2" '{id: $id, type: "https://example.com/Upgrade", "https://example.com/count": {type: "Property", value: $v}}'
}

# history <entity>: its attribute's values in the history, oldest first, "deleted" for a deletion
history() {
    sql "SELECT string_agg(CASE WHEN deleted THEN 'deleted' ELSE value END, ',' ORDER BY \"observedAt\") FROM attributes WHERE \"entityId\" = '$1'"
}

connect_replicas() { k patch kafkaconnect kafka-connect --type merge -p "{\"spec\":{\"replicas\":$1}}"; }
no_connect_pod() { no_pods -l app.kubernetes.io/instance=kafka-connect; }
