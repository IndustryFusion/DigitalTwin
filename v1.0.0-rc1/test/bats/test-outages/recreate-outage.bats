#!/usr/bin/env bats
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
# The Debezium bridge is down while an entity is deleted and created again in
# Scorpio, and reads both a minute later (#1513). The entity counts as
# existing, with its new values: in the attributes topic and in the history.
#
# The validation isn't deployed in this shard, so its verdict isn't checked
# here; it takes the same records from the same topic.

load outage

SKIP=
RUN=$(date +%s)

setup_file() { outage_setup_file; }
teardown_file() { outage_teardown_file; }
teardown() { outage_teardown; }

# entity <value>: with an attribute that has observedAt, and one that has only
# the modifiedAt Scorpio gives it
entity() {
    jq -cn --arg id "urn:outage:recreated:${RUN}" --argjson v "$1" --arg at "$(date -u +%FT%T.%3NZ)" '{id: $id, type: "https://example.com/Outage",
        "https://example.com/observed": {type: "Property", value: $v, observedAt: $at},
        "https://example.com/modified": {type: "Property", value: $v}}'
}

# kept <offset>: per attribute of the entity what the validation and the
# history keep of the attribute topic: the newest observedAt, of equal ones
# the later record
kept() {
    records_since "${ATTRIBUTES_TOPIC}" "$1" | python3 -c '
import json, sys
kept = {}
for line in sys.stdin:
    try:
        r = json.loads(line)
    except ValueError:
        continue
    if not isinstance(r, dict) or r.get("entityId") != sys.argv[1]:
        continue
    if r["name"] not in kept or r["observedAt"] >= kept[r["name"]]["observedAt"]:
        kept[r["name"]] = r
for name, r in sorted(kept.items()):
    print(name, "deleted" if r.get("deleted") else r.get("attributeValue"))
' "urn:outage:recreated:${RUN}"
}

both_are() { # <offset> <state>
    local seen
    seen=$(kept "$1")
    echo "${seen}"
    [ "$(grep -c " $2\$" <<<"${seen}")" = 2 ]
}

history_both_are() { # <state>
    local seen
    seen=$(sql "SELECT DISTINCT ON (\"attributeId\") \"attributeId\", CASE WHEN deleted THEN 'deleted' ELSE value END FROM attributes
        WHERE \"entityId\" = 'urn:outage:recreated:${RUN}' ORDER BY \"attributeId\", \"observedAt\" DESC, \"modifiedAt\" DESC")
    echo "${seen}"
    [ "$(grep -c "|$1\$" <<<"${seen}")" = 2 ]
}

@test "an entity deleted and created again while the Debezium bridge is down exists afterwards, with its new values" {
    $SKIP
    start=$(topic_end "${ATTRIBUTES_TOPIC}")
    [ "$(ngsild POST "" "$(entity 1)")" = 201 ]
    wait_until 120 "the entity is in the attributes topic" both_are "${start}" 1
    stop_deployment debezium-bridge app=debezium-bridge
    [ "$(ngsild DELETE "/urn:outage:recreated:${RUN}")" = 204 ]
    sleep 2
    [ "$(ngsild POST "" "$(entity 5)")" = 201 ]
    # behind by a minute: a deletion stamped when it is processed would win
    sleep 60
    start_deployment debezium-bridge 180
    wait_until 180 "the bridge has read the deletion and the re-creation" both_are "${start}" 5
    kept "${start}"
    wait_until 180 "the history has the entity as it is" history_both_are 5
    ngsild DELETE "/urn:outage:recreated:${RUN}"
}
