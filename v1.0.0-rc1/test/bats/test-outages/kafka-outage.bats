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
# Kafka is stopped and comes back. No change and no device value is lost
# after that, and the order of the changes stays.

load outage

SKIP=
RUN=$(date +%s)

setup_file() { outage_setup_file; }
teardown_file() { outage_teardown_file; }
teardown() { outage_teardown; }

# changes <entity> <from> <to>: what Debezium writes while a value counts up
changes() {
    python3 - "$@" <<'PY'
import json, sys
name, first, last = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
ngsild = 'https://uri.etsi.org/ngsi-ld/'
def row(n):
    entity = {'@id': name, '@type': ['https://example.com/Outage'],
              'https://example.com/count': [{'@type': [ngsild + 'Property'], ngsild + 'hasValue': [{'@value': n}]}]}
    return {'id': name, 'e_types': ['https://example.com/Outage'], 'entity': json.dumps(entity)}
for n in range(first, last + 1):
    print(name + '|' + json.dumps({'before': row(n - 1), 'after': row(n)}))
PY
}

# every_change <entity> <from> <to>: of the attribute records on stdin
every_change() {
    python3 - "$@" 3<&0 <<'PY'
import json, os, sys
name, first, last = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
seen = []
for line in os.fdopen(3):
    try:
        record = json.loads(line)
    except ValueError:
        continue
    if isinstance(record, dict) and record.get('entityId') == name and not record.get('deleted'):
        seen.append(int(float(record['attributeValue'])))
missing = sorted(set(range(first, last + 1)) - set(seen))
# A change that came again after a break may stand there twice, with those
# after it. The order is right when each value first stands after the smaller
# ones and the last record holds the last value.
firsts = list(dict.fromkeys(seen))
print(f'{len(seen)} records of {name}, {len(missing)} missing {missing[:5]}, last {seen[-1] if seen else None}')
sys.exit(0 if not missing and firsts == sorted(firsts) and seen[-1] == last else 1)
PY
}

last_change_arrived() { # <entity> <value> <offset>
    records_since "${ATTRIBUTES_TOPIC}" "$3" | grep -F "\"$1\"" | tail -1 | jq -e --arg v "$2" '(.attributeValue | tostring) == $v'
}

@test "an MQTT bridge that started without Kafka delivers device values once Kafka is back, and the watchdog reports it meanwhile" {
    $SKIP
    stop_kafka
    k delete pod -l app=mqtt-bridge --timeout=120s
    # it stays ready: EMQX authenticates its clients through this pod
    wait_until 120 "the new MQTT bridge is ready" deployment_ready mqtt-bridge
    reported=0
    wait_until 420 "the watchdog reports the missing producer" bridge_alert "[critical] mqtt-bridge/BridgeHealth: no Kafka producer" && reported=1
    start_kafka
    start=$(topic_end "${ATTRIBUTES_TOPIC}")
    token=$(device_token outagedevice outagegateway)
    arrived=0
    for n in $(seq 1 12); do
        mosquitto_pub -L "mqtt://outagedevice:${token}@emqx-listeners:1883/spBv1.0/${NAMESPACE}/DDATA/outagegateway/outagedevice" \
            -m "{\"timestamp\":$(date +%s%3N),\"metrics\":[{\"name\":\"Property/https://example.com/outage\",\"timestamp\":$(date +%s%3N),\"dataType\":\"string\",\"value\":\"outage-${RUN}-${n}\"}],\"seq\":1}"
        sleep 5
        if records_since "${ATTRIBUTES_TOPIC}" "${start}" | grep -F "outage-${RUN}-"; then arrived=1; break; fi
    done
    echo "value ${n} of 12 was the first to arrive: ${arrived}"
    [ "${arrived}" = 1 ]
    [ "${reported}" = 1 ]
    wait_until 300 "the watchdog closes the alert" bridge_alert "[normal] mqtt-bridge/BridgeHealth"
}

# This guards the whole chain and the order. It isn't the proof of #1501: after
# a stop of this length the bridge of before had ended itself, and Kafka gave it
# the change again. It lost one only when Kafka was back within about 10 s,
# while a send was in flight, which no cluster can be made to do on time. The
# proof is in KafkaBridge/test/bridgesKeepRecordsTest.js.
@test "every change arrives, in order, when Kafka stops in the middle of them" {
    $SKIP
    last=15000
    name="urn:outage:kafka:${RUN}"
    real="urn:outage:scorpio:${RUN}"
    [ "$(ngsild POST "" "{\"id\":\"${real}\",\"type\":\"https://example.com/Outage\",\"https://example.com/count\":{\"type\":\"Property\",\"value\":1}}")" = 201 ]
    start=$(topic_end "${ATTRIBUTES_TOPIC}")
    stop_deployment debezium-bridge app=debezium-bridge
    changes "${name}" 1 "${last}" | produce "${CHANGES_TOPIC}"
    start_deployment debezium-bridge 120
    wait_until 180 "the bridge is in the middle of the changes" has_grown_by "${ATTRIBUTES_TOPIC}" "${start}" 1500
    stop_kafka
    # a change in Scorpio meanwhile, for the whole chain
    update='{"https://example.com/count":{"type":"Property","value":2}}'
    during=$(ngsild PATCH "/${real}/attrs" "${update}")
    echo "Scorpio answered ${during} to a change without Kafka"
    sleep 75
    start_kafka
    passed=$(records_since "${ATTRIBUTES_TOPIC}" "${start}" | grep -cF "\"${name}\"" || true)
    echo "${passed} of ${last} changes had passed shortly after Kafka was back"
    # or the outage didn't cut them in two, and the test shows nothing
    [ "${passed}" -lt "${last}" ]
    [[ "${during}" == 20* ]] || [[ "$(ngsild PATCH "/${real}/attrs" "${update}")" == 20* ]]
    wait_until 600 "the last change arrived" last_change_arrived "${name}" "${last}" "${start}"
    records_since "${ATTRIBUTES_TOPIC}" "${start}" | every_change "${name}" 1 "${last}"
    wait_until 600 "the change made in Scorpio arrived" last_change_arrived "${real}" 2 "${start}"
    ngsild DELETE "/${real}"
}
