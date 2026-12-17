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
# The history is complete after an outage of its database, and after records
# that the bridge hadn't read yet were deleted from Kafka.
#
# Last of the suites: Scorpio, Keycloak and Debezium use the same database.

load outage

SKIP=
RUN=$(date +%s)

setup_file() { outage_setup_file; }
teardown_file() { outage_teardown_file; }
teardown() { outage_teardown; }

# values <entity> <from> <to> [<per second>]: one attribute each
values() {
    python3 - "$@" <<'PY'
import json, sys, time
name, first, last = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rate = int(sys.argv[4]) if len(sys.argv) > 4 else 0
for n in range(first, last + 1):
    attribute = f'https://example.com/value{n}'
    print(name + '|' + json.dumps({
        'id': f'{name}\\{attribute}', 'entityId': name, 'name': attribute, 'nodeType': '@value',
        'type': 'https://uri.etsi.org/ngsi-ld/Property', 'datasetId': '@none', 'attributeValue': str(n), 'synced': True}))
    if rate and n % rate == 0:
        sys.stdout.flush()
        time.sleep(1)
PY
}

# as produce, without its limit of two minutes
produce_for_long() {
    k exec -i "${TOOLS}" -- env KAFKA_HEAP_OPTS=-Xmx128M /opt/kafka/bin/kafka-console-producer.sh \
        --bootstrap-server my-cluster-kafka-bootstrap:9092 --topic "$1" --property parse.key=true --property 'key.separator=|'
}

rows() { sql "SELECT count(*) FROM attributes WHERE \"entityId\" = '$1'"; }

history_has() { # <entity> <rows>
    local n
    n=$(rows "$1")
    echo "${n} of $2 values of $1 in the history"
    [ "${n}" -ge "$2" ]
}

@test "the history goes on with the oldest record left when Kafka deleted those the bridge had still to read" {
    $SKIP
    name="urn:outage:retention:${RUN}"
    values "${name}" 1 10 | produce "${ATTRIBUTES_TOPIC}"
    wait_until 120 "the history works before that" history_has "${name}" 10
    stop_deployment timescaledb-bridge app=timescaledb-bridge
    values "${name}" 11 60 | produce "${ATTRIBUTES_TOPIC}"
    # what the topic's retention does after an hour: its start moves past the
    # bridge's position
    start=$(topic_end "${ATTRIBUTES_TOPIC}")
    values "${name}" 61 160 | produce "${ATTRIBUTES_TOPIC}"
    k exec -i "${TOOLS}" -- sh -c 'cat > /tmp/delete.json' \
        <<<"{\"version\":1,\"partitions\":[{\"topic\":\"${ATTRIBUTES_TOPIC}\",\"partition\":0,\"offset\":${start}}]}"
    kafka kafka-delete-records.sh --offset-json-file /tmp/delete.json
    start_deployment timescaledb-bridge 120
    wait_until 180 "the records that are left are in the history" history_has "${name}" 110
    [ "$(rows "${name}")" = 110 ]
}

@test "the history is complete when its database stopped while values came in" {
    $SKIP
    name="urn:outage:database:${RUN}"
    last=24000
    values "${name}" 1 "${last}" 400 | produce_for_long "${ATTRIBUTES_TOPIC}" >/dev/null 2>&1 3>&- &
    producer=$!
    wait_until 120 "values come in" history_has "${name}" 1500
    stop_database
    sleep 30
    start_database
    wait "${producer}"
    wait_until 600 "every value is in the history" history_has "${name}" "${last}"
    [ "$(rows "${name}")" = "${last}" ]
}
