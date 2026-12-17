#!/usr/bin/env bats

if [ -z "${SELF_HOSTED_RUNNER}" ]; then
    SUDO="sudo -E"
fi
DEBUG=${DEBUG:-false} # set this to true to disable starting and stopping of kubefwd
ALERT1=/tmp/ALERT1
ALERT2=/tmp/ALERT2
ALERT3=/tmp/ALERT3
ALERT4=/tmp/ALERT4
ALERT5=/tmp/ALERT5
ALERT6=/tmp/ALERT6
ALERT7=/tmp/ALERT7
ALERTS_TOPIC=iff.alerts
BULK_ALERTS_TOPIC=iff.alerts.bulk
KAFKACAT_ATTRIBUTES=/tmp/KAFKACAT_ATTRIBUTES
KAFKACAT_ATTRIBUTES_FILTERED=/tmp/KAFKACAT_ATTRIBUTES_FILTERED  
KAFKA_BOOTSTRAP=my-cluster-kafka-bootstrap:9092


cat << EOF | tr -d '\n' > ${ALERT1}
{"resource":"urn:plasmacutter-test:12345","event":"Test event"};{
  "resource": "urn:plasmacutter-test:12345",
  "event": "Test event",
  "environment": "Development",
  "service": ["E2E test"],
  "severity": "ok",
  "customer": "test",
  "text": "OK"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT2}
{"resource":"urn:plasmacutter-test:12345","event":"Test event"};{
  "resource": "urn:plasmacutter-test:12345",
  "event": "Test event",
  "environment": "Development",
  "service": ["E2E test"],
  "severity": "warning",
  "customer": "test",
  "text": "Warning"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT3}
{"resource":"urn:plasmacutter-test:12345","event":"Test event"};{
  "resource": "urn:plasmacutter-test:12345",
  "event": "Test event",
  "environment": "Development",
  "service": [
    "E2E test"
  ],
  "severity": "critical",
  "customer": "test",
  "text": "critical"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT4}
{"resource":"urn:plasmacutter-test:12345","event":"Test event"};{
  "resource": "urn:plasmacutter-test:12345",
  "event": "Test event",
  "environment": "Development",
  "service": [
    "E2E test"
  ],
  "severity": "flush",
  "customer": "test",
  "text": "critical"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT5}
{"resource":"urn:plasmacutter-test:xxxx","event":"Test event"};{
  "resource": "urn:plasmacutter-test:xxxx",
  "event": "Test event",
  "environment": "Development",
  "service": [
    "E2E test"
  ],
  "severity": "flush",
  "customer": "test",
  "text": "critical"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT6}
{"resource":"urn:plasmacutter-test:xxxx","event":"Test event"};{
  "resource": "urn:plasmacutter-test:xxxx",
  "event": "Test event",
  "environment": "Development",
  "service": [
    "E2E test"
  ],
  "severity": "flush",
  "customer": "test",
  "text": "criticalx"
}
EOF

cat << EOF | tr -d '\n' > ${ALERT7}
{"resource":"urn:plasmacutter-test:12345","event":"Test event"};{
  "resource": "urn:plasmacutter-test:12345",
  "event": "Test event",
  "environment": "Development",
  "service": ["E2E test"],
  "severity": "flush",
  "customer": "test",
  "text": "OKok"
}
EOF

compare_attributes1() {
    cat << EOF | diff "$1" - >&3
{"resource":"urn:plasmacutter-test:12345","event":"Test event","environment":"Development","service":["E2E test"],"severity":"ok","customer":"test","text":"OK","timeout":0}
{"resource":"urn:plasmacutter-test:12345","event":"Test event","environment":"Development","service":["E2E test"],"severity":"warning","customer":"test","text":"Warning","timeout":0}
{"resource":"urn:plasmacutter-test:12345","event":"Test event","environment":"Development","service":["E2E test"],"severity":"ok","customer":"test","text":"OK","timeout":0}
{"resource":"urn:plasmacutter-test:12345","event":"Test event","environment":"Development","service":["E2E test"],"severity":"critical","customer":"test","text":"critical","timeout":0}
{"resource":"urn:plasmacutter-test:12345","event":"Test event","environment":"Development","service":["E2E test"],"severity":"ok","customer":"test","text":"OK","timeout":0}
EOF
}

setup() {
    # shellcheck disable=SC2086
    [ $DEBUG = "true" ] || (exec ${SUDO} kubefwd -n iff -l app.kubernetes.io/name=kafka svc  >/dev/null 2>&1) &
    echo "# launched kubefwd for kafka, wait some seconds to give kubefwd to launch the services"
    sleep 2
}
teardown(){
    echo "# now killing kubefwd"
    # shellcheck disable=SC2086
    [ $DEBUG = "true" ]  || ${SUDO} killall kubefwd
}


# Core Services forwards an alert once it was quiet for a second (openspec
# contracts/alert-forwarding; alertForwarding.quietMilliseconds), and only when
# its severity or text changed. So the changes below are further apart than
# that, one after the other is forwarded, and a pair sent at once, which ends
# where it began, is not. The second alert (ALERT5, ALERT6) shows that one alert
# does not wait for another.
@test "verify only changes of alert sequence from alerts.bulk are forwarded to alerts topic" {
    (exec stdbuf -oL kafkacat -C -t ${ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -o end -f '%s\n'>${KAFKACAT_ATTRIBUTES}) &
    sleep 2 # wait for next aggregation window
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT4}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT5}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT7}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT1}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT6}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT2}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT5}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT1}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT6}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT1}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT5}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT3}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT6}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT3}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT5}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT1}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT6}
    sleep 1
    kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';' <${ALERT1}
    sleep 3
    # raised and cleared at once: no operator sees it
    { cat "${ALERT3}"; echo; cat "${ALERT1}"; echo; } \
        | kafkacat -P -t ${BULK_ALERTS_TOPIC} -b ${KAFKA_BOOTSTRAP} -K';'
    sleep 3
    killall kafkacat
    grep -v flush  < ${KAFKACAT_ATTRIBUTES} | grep -v '^$' > ${KAFKACAT_ATTRIBUTES_FILTERED}
    run compare_attributes1 ${KAFKACAT_ATTRIBUTES_FILTERED}
    [ "$status" -eq 0 ]
}
