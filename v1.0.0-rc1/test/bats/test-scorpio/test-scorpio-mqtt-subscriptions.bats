#!/usr/bin/env bats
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

# shellcheck disable=SC2005

DEBUG=${DEBUG:-false}
SKIP=
NAMESPACE=iff
USER_SECRET=secret/credential-iff-realm-user-iff
USER=realm_user
CLIENT_ID=scorpio
KEYCLOAK_URL=http://keycloak.local/auth/realms
MQTT_URL=emqx-listeners:1883
MQTT_TOPIC_NAME="scorpio-test"
# the only non-Sparkplug topics a Factory-* token may use (KafkaBridge README, "MQTT topics")
MQTT_NOTIFY_TOPIC="notifications/${NAMESPACE}/bats-test"
MQTT_OTHER_REALM_NOTIFY_TOPIC="notifications/other-realm/bats-test"
FACTORY_SUB_ID=urn:subscription-test:factory
FACTORY_SUBSCRIPTION=/tmp/FACTORY_SUBSCRIPTION
MQTT_SUB=/tmp/MQTT_SUB
MQTT_FACTORY_SUB=/tmp/MQTT_FACTORY_SUB
MQTT_SPB_TOPIC="spBv1.0/${NAMESPACE}/DDATA/testgateway/testdevice"
MQTT_WRONG_REALM_TOPIC="spBv1.0/wrong-realm/DDATA/testgateway/testdevice"
MQTT_FACTORY_MSG='{"factory_test":true,"timestamp":1655974018778}'
DEVICE_CLIENT_ID=device
DEVICE_ID=testdevice
GATEWAY_ID=testgateway
PLASMACUTTER_ID=urn:plasmacutter-test:12345
PLASMACUTTER2_ID=urn:plasmacutter-test:12346
SUB_ID=urn:subscription-test:1
CUTTER=/tmp/CUTTER
CUTTER_MERGE=/tmp/CUTTER_MERGE
CUTTER2=/tmp/CUTTER2
CUTTERS_BATCH_MERGE=/tmp/CUTTERS_BATCH_MERGE
SUBSCRIPTION=/tmp/SUBSCRIPTION
TMPTMP=/tmp/tmptmp

# Function definitions
get_adminPassword() {
    kubectl -n iff get cm/bridge-configmap -o jsonpath="{.data['config\.json']}" | jq .mqtt.adminPassword
}

get_adminUsername() {
    kubectl -n iff get cm/bridge-configmap -o jsonpath="{.data['config\.json']}" | jq .mqtt.adminUsername
}

get_password() {
    kubectl -n ${NAMESPACE} get ${USER_SECRET} -o jsonpath='{.data.password}' | base64 -d
}

get_token() {
    curl -d "client_id=${CLIENT_ID}" -d "username=${USER}" -d "password=$password" -d 'grant_type=password' "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq ".access_token" | tr -d '"'
}

get_vanilla_refresh_and_access_token() {
    curl -X POST "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" \
        -d "client_id=${DEVICE_CLIENT_ID}" \
        -d "grant_type=password" \
        -d "username=${USER}" \
        -d "password=${password}"
}

get_refreshed_device_token() {
    curl -X POST "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" \
        -d "client_id=${DEVICE_CLIENT_ID}" \
        -d "grant_type=refresh_token" \
        -d "refresh_token=$1" \
        -d "orig_token=$2" \
        -H "X-DeviceID: ${DEVICE_ID}" \
        -H "X-GatewayID: ${GATEWAY_ID}" \
        | jq ".access_token" | tr -d '"'
}

create_subscription() {
    curl -vv -X POST -H "Authorization: Bearer $1" -d @"$2" http://ngsild.local/ngsi-ld/v1/subscriptions/ -H "Content-Type: application/ld+json"
}

delete_subscription() {
    curl -vv -X DELETE -H "Authorization: Bearer $1" http://ngsild.local/ngsi-ld/v1/subscriptions/"$2" -H "Content-Type: application/ld+json"
}

create_ngsild() {
    curl -vv -X POST -H "Authorization: Bearer $1" -d @"$2" http://ngsild.local/ngsi-ld/v1/entities/ -H "Content-Type: application/ld+json"
}

delete_ngsild() {
    curl -vv -X DELETE -H "Authorization: Bearer $1" http://ngsild.local/ngsi-ld/v1/entities/"$2" -H "Content-Type: application/ld+json"
}

update_ngsild() {
    curl -vv -X PATCH -H "Authorization: Bearer $1" -d @"$2" http://ngsild.local/ngsi-ld/v1/entities/"$3" -H "Content-Type: application/ld+json"
}

batch_merge_ngsild() {
    curl -vv -X POST -H "Authorization: Bearer $1" -d @"$2" http://ngsild.local/ngsi-ld/v1/entityOperations/merge -H "Content-Type: application/ld+json"
}

setup() {
    if [ "$DEBUG" != "true" ]; then
        echo "This test works only in debug mode. Set DEBUG=true."
        exit 1
    fi
}

# Create CUTTER file
cat << EOF > ${CUTTER}
{
 "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
 "id": "${PLASMACUTTER_ID}",
 "type": "https://industry-fusion.com/types/v0.9/plasmacutter_test",
 "https://industry-fusion.com/types/v0.9/state": {
 "type": "Property",
 "value": "ON",
 "datasetId": "urn:cutter:test1"
 }
}
EOF

# Update the entity with a new state value
cat << EOF > ${CUTTER_MERGE}
{
  "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
  "https://industry-fusion.com/types/v0.9/state": {
    "type": "Property",
    "value": "OFF",
    "datasetId": "urn:cutter:test1"
  }
}
EOF

# A second cutter, and a batch merge of both (contracts/context-broker, Notifications of subscriptions)
jq --arg id "${PLASMACUTTER2_ID}" '.id = $id' ${CUTTER} > ${CUTTER2}
cat << EOF > ${CUTTERS_BATCH_MERGE}
[
  {
    "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
    "id": "${PLASMACUTTER_ID}",
    "https://industry-fusion.com/types/v0.9/state": {"type": "Property", "value": "OFF", "datasetId": "urn:cutter:test1"}
  },
  {
    "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
    "id": "${PLASMACUTTER2_ID}",
    "https://industry-fusion.com/types/v0.9/state": {"type": "Property", "value": "OFF", "datasetId": "urn:cutter:test1"}
  }
]
EOF

# Create SUBSCRIPTION file
admin_password=$(get_adminPassword | tr -d '"')
admin_username=$(get_adminUsername | tr -d '"')
cat << EOF > ${SUBSCRIPTION}
{
 "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
 "id": "${SUB_ID}",
 "type": "Subscription",
 "entities": [{
 "type": "https://industry-fusion.com/types/v0.9/plasmacutter_test"
 }],
 "notification": {
 "endpoint": {
 "uri": "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}",
 "accept": "application/json"
 }
 }
}
EOF

compare_mqtt_sub() {
    local mqtt_file="$1"
    local temp_file=$TMPTMP

    # Process the MQTT_SUB file to get the last message's data
    jq -s 'last | .body.data[0]' "$mqtt_file" > "$temp_file"

    # Compare only the fields we're interested in
    cat << EOF | jq -S | diff <(jq -S '{
        id,
        type,
        "https://industry-fusion.com/types/v0.9/state": {
            type: ."https://industry-fusion.com/types/v0.9/state".type,
            value: ."https://industry-fusion.com/types/v0.9/state".value,
            datasetId: ."https://industry-fusion.com/types/v0.9/state".datasetId
        }
    }' "$temp_file") - >&3
{
  "id": "${PLASMACUTTER_ID}",
  "type": "https://industry-fusion.com/types/v0.9/plasmacutter_test",
  "https://industry-fusion.com/types/v0.9/state": {
    "type": "Property",
    "value": "ON",
    "datasetId": "urn:cutter:test1"
  }
}
EOF
}

compare_mqtt_sub_update() {
    local mqtt_file="$1"
    local temp_file=$TMPTMP

    # Process the MQTT_SUB file to get the last message's data
    jq -s 'last | .body.data[0]' "$mqtt_file" > "$temp_file"

    # Compare only the fields we're interested in, maintaining the correct structure
    cat << EOF | jq -S | diff <(jq -S '{
        id,
        type,
        "https://industry-fusion.com/types/v0.9/state": {
            type: ."https://industry-fusion.com/types/v0.9/state".type,
            value: ."https://industry-fusion.com/types/v0.9/state".value,
            datasetId: ."https://industry-fusion.com/types/v0.9/state".datasetId
        }
    }' "$temp_file") - >&3
{
  "id": "${PLASMACUTTER_ID}",
  "type": "https://industry-fusion.com/types/v0.9/plasmacutter_test",
  "https://industry-fusion.com/types/v0.9/state": {
    "type": "Property",
    "value": "OFF",
    "datasetId": "urn:cutter:test1"
  }
}
EOF
}

# The ids of the entities notified with the state $2, one per line; the number of messages doesn't matter
# $1: file of the MQTT messages
# A message without body.data is skipped, and state matches as one instance or as an array of instances: jq stopped
# at the first of either before, and every message after it was ignored (#1222).
notified_ids() {
    jq -r --arg state "$2" '.body.data[]?
        | select(([."https://industry-fusion.com/types/v0.9/state"] | flatten | map(.value?) | index($state)) != null)
        | .id' "$1" | sort -u
}

# Waits up to $3 seconds until both cutters are notified with the state $2
# $1: file of the MQTT messages
wait_for_both_cutters() {
    local expected
    expected=$(printf '%s\n%s' "$PLASMACUTTER_ID" "$PLASMACUTTER2_ID")
    for _ in $(seq 1 "$3"); do
        [ "$(notified_ids "$1" "$2")" = "$expected" ] && return 0
        sleep 1
    done
    return 1
}

check_no_delete_notification() {
    local message_count
    message_count=$(jq -s 'length' "$1")

    # We expect to see 2 messages: one for creation, one for update
    if [ "$message_count" -eq 0 ]; then
        return 0
    else
        echo "Expected 0 messages, but found $message_count" >&2
        return 1
    fi
}

@test "verify mqtt subscription after entity creation" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    delete_ngsild "$token" "$PLASMACUTTER_ID" || echo "Could not delete $PLASMACUTTER_ID. But that is okay."
    sleep 2
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" >${MQTT_SUB}) &
    sleep 2
    create_subscription "$token" "$SUBSCRIPTION"
    sleep 2
    create_ngsild "$token" "$CUTTER"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true
    delete_subscription "$token" "$SUB_ID"

    run compare_mqtt_sub ${MQTT_SUB}
    [ "$status" -eq 0 ]
}

@test "verify mqtt subscription after entity creation and update" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    delete_ngsild "$token" "$PLASMACUTTER_ID" || echo "Could not delete $PLASMACUTTER_ID. But that is okay."
    sleep 2
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" >${MQTT_SUB}) &
    sleep 2
    create_ngsild "$token" "$CUTTER"
    sleep 2
    create_subscription "$token" "$SUBSCRIPTION"
    sleep 2
    update_ngsild "$token" "$CUTTER_MERGE" "$PLASMACUTTER_ID"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true
    delete_subscription "$token" "$SUB_ID"

    run compare_mqtt_sub_update ${MQTT_SUB}
    [ "$status" -eq 0 ]
}

@test "verify mqtt notifications of every entity after a batch merge" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    delete_ngsild "$token" "$PLASMACUTTER_ID" || echo "Could not delete $PLASMACUTTER_ID. But that is okay."
    delete_ngsild "$token" "$PLASMACUTTER2_ID" || echo "Could not delete $PLASMACUTTER2_ID. But that is okay."
    sleep 2
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" >${MQTT_SUB}) &
    sleep 2
    create_subscription "$token" "$SUBSCRIPTION"
    sleep 2
    create_ngsild "$token" "$CUTTER"
    create_ngsild "$token" "$CUTTER2"
    # A new subscription becomes active after a while: both creations notified show that it is
    run wait_for_both_cutters ${MQTT_SUB} ON 30
    created=$status
    batch_merge_ngsild "$token" "$CUTTERS_BATCH_MERGE"
    run wait_for_both_cutters ${MQTT_SUB} OFF 20
    merged=$status
    killall mosquitto_sub 2>/dev/null || true
    delete_subscription "$token" "$SUB_ID"
    delete_ngsild "$token" "$PLASMACUTTER2_ID" || true

    echo "# notified with ON: $(notified_ids ${MQTT_SUB} ON | tr '\n' ' '), with OFF: $(notified_ids ${MQTT_SUB} OFF | tr '\n' ' ')" >&3
    [ "$created" -eq 0 ]
    [ "$merged" -eq 0 ]
}

@test "verify no mqtt notification after entity creation and deletion" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    delete_ngsild "$token" "$PLASMACUTTER_ID" || echo "Could not delete $PLASMACUTTER_ID. But that is okay."
    sleep 2
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" >${MQTT_SUB}) &
    sleep 2
    create_ngsild "$token" "$CUTTER"
    sleep 2
    create_subscription "$token" "$SUBSCRIPTION"
    sleep 2
    delete_ngsild "$token" "$PLASMACUTTER_ID"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true
    delete_subscription "$token" "$SUB_ID"

    run check_no_delete_notification ${MQTT_SUB}
    [ "$status" -eq 0 ]
}

@test "verify factory user can subscribe to arbitrary SparkplugB topic" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_until_received "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_SPB_TOPIC}" \
        "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_SPB_TOPIC}"

    run grep -q "factory_test" "${MQTT_FACTORY_SUB}"
    [ "$status" -eq 0 ]
}

@test "verify factory user publish to SparkplugB topic is silently dropped" {
    $SKIP
    password=$(get_password)
    token=$(get_token)
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_SPB_TOPIC}" >"${MQTT_FACTORY_SUB}") &
    sleep 2
    mosquitto_pub -L "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_SPB_TOPIC}" -m "${MQTT_FACTORY_MSG}"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true

    # EMQX deny_action=ignore silently drops the publish; factory subscriber receives nothing
    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

# factory_pub_until_received <publish url> <subscribe url> [seconds]: subscribes,
# then publishes once a second until the subscriber has the message or the
# time is up (#1413: a single publish after a fixed wait missed a subscriber
# that connected late). For the tests that expect delivery; the ones that
# expect none keep factory_pub_sub's fixed window.
factory_pub_until_received() {
    local deadline=$((SECONDS + ${3:-20})) pid
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "$2" >"${MQTT_FACTORY_SUB}") &
    pid=$!
    while [ "${SECONDS}" -lt "${deadline}" ]; do
        mosquitto_pub -L "$1" -m "${MQTT_FACTORY_MSG}"
        sleep 1
        grep -q "factory_test" "${MQTT_FACTORY_SUB}" && break
    done
    kill "${pid}" 2>/dev/null || true
    wait "${pid}" 2>/dev/null || true
}

# factory_pub_sub <publisher url> <subscriber url>: publishes the factory message, the subscriber's output in MQTT_FACTORY_SUB
factory_pub_sub() {
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "$2" >"${MQTT_FACTORY_SUB}") &
    sleep 2
    mosquitto_pub -L "$1" -m "${MQTT_FACTORY_MSG}"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true
}

@test "verify factory user can subscribe to a notification topic of its realm" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_until_received "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}" \
        "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}"

    run grep -q "factory_test" "${MQTT_FACTORY_SUB}"
    [ "$status" -eq 0 ]
}

@test "verify factory user can publish to a notification topic of its realm" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_until_received "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}" \
        "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}"

    run grep -q "factory_test" "${MQTT_FACTORY_SUB}"
    [ "$status" -eq 0 ]
}

@test "verify factory user cannot publish to an arbitrary non-SparkplugB topic" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_sub "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_TOPIC_NAME}" \
        "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}"

    # EMQX deny_action=ignore drops the publish; the admin subscriber receives nothing
    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

@test "verify factory user cannot subscribe to an arbitrary non-SparkplugB topic" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_sub "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" \
        "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_TOPIC_NAME}"

    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

@test "verify factory user cannot publish to the notification topic of another realm" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    factory_pub_sub "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_OTHER_REALM_NOTIFY_TOPIC}" \
        "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_OTHER_REALM_NOTIFY_TOPIC}"

    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

@test "verify a subscription with the factory user's token in its MQTT endpoint delivers under the notification prefix" {
    $SKIP
    password=$(get_password)
    token=$(get_token)
    delete_ngsild "$token" "$PLASMACUTTER_ID" || echo "Could not delete $PLASMACUTTER_ID. But that is okay."
    # Scorpio publishes the notification with the token the endpoint carries, as for XANA's live updates
    jq --arg id "${FACTORY_SUB_ID}" --arg uri "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}" \
        '.id = $id | .notification.endpoint.uri = $uri' "${SUBSCRIPTION}" > "${FACTORY_SUBSCRIPTION}"
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_NOTIFY_TOPIC}" >"${MQTT_FACTORY_SUB}") &
    sleep 2
    create_subscription "$token" "${FACTORY_SUBSCRIPTION}"
    sleep 2
    create_ngsild "$token" "$CUTTER"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true
    delete_subscription "$token" "${FACTORY_SUB_ID}"
    delete_ngsild "$token" "$PLASMACUTTER_ID" || true

    run grep -q "${PLASMACUTTER_ID}" "${MQTT_FACTORY_SUB}"
    [ "$status" -eq 0 ]
}

@test "verify factory user cannot subscribe to SparkplugB topic with wrong realm" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    token=$(get_token)
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${USER}:${token}@${MQTT_URL}/${MQTT_WRONG_REALM_TOPIC}" >"${MQTT_FACTORY_SUB}") &
    sleep 2
    mosquitto_pub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_WRONG_REALM_TOPIC}" -m "${MQTT_FACTORY_MSG}"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true

    # subscription to wrong-realm SparkplugB is denied; no message received
    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

@test "verify device cannot subscribe to non-SparkplugB topic" {
    $SKIP
    admin_password=$(get_adminPassword | tr -d '"')
    admin_username=$(get_adminUsername | tr -d '"')
    password=$(get_password)
    device_tokens=$(get_vanilla_refresh_and_access_token)
    refresh_token=$(echo "$device_tokens" | jq ".refresh_token" | tr -d '"')
    access_token=$(echo "$device_tokens" | jq ".access_token" | tr -d '"')
    device_token=$(get_refreshed_device_token "${refresh_token}" "${access_token}")
    : > "${MQTT_FACTORY_SUB}"
    (exec stdbuf -oL mosquitto_sub -L "mqtt://${DEVICE_ID}:${device_token}@${MQTT_URL}/${MQTT_TOPIC_NAME}" >"${MQTT_FACTORY_SUB}") &
    sleep 2
    mosquitto_pub -L "mqtt://${admin_username}:${admin_password}@${MQTT_URL}/${MQTT_TOPIC_NAME}" -m "${MQTT_FACTORY_MSG}"
    sleep 2
    killall mosquitto_sub 2>/dev/null || true

    # device subscription to non-SparkplugB topic is denied; no message received
    [ ! -s "${MQTT_FACTORY_SUB}" ]
}

# acl_answer <query string>: the deployed bridge's ACL answer to a request sent
# straight to it, not through EMQX (which always sends each parameter once).
acl_answer() {
    local port pf answer=""
    port=$(kubectl -n "${NAMESPACE}" get svc/mqtt-bridge -o jsonpath='{.spec.ports[0].port}')
    local local_port=$((20000 + RANDOM % 10000))
    kubectl -n "${NAMESPACE}" port-forward svc/mqtt-bridge "${local_port}:${port}" >/dev/null 2>&1 &
    pf=$!
    for _ in $(seq 1 20); do
        curl -s -o /dev/null --max-time 2 "http://127.0.0.1:${local_port}/v1/api/health" && break
        sleep 1
    done
    answer=$(curl -s --max-time 5 "http://127.0.0.1:${local_port}/acl?$1" || true)
    kill "$pf" 2>/dev/null || true
    echo "$answer"
}

@test "the bridge's ACL decides a well-formed request sent straight to it" {
    run acl_answer 'username=bats&clientid=bats&action=subscribe&topic=%24SYS%2Fbats'
    echo "answer: $output"
    [ "$output" = '{"result":"allow"}' ]
}

@test "the bridge's ACL denies a topic given twice, and keeps answering" {
    run acl_answer 'username=bats&clientid=bats&action=subscribe&topic=%24SYS%2Fbats&topic=%24SYS%2Fother'
    echo "answer: $output"
    [ "$output" = '{"result":"deny"}' ]
    sleep 2
    run acl_answer 'username=bats&clientid=bats&action=subscribe&topic=%24SYS%2Fbats'
    echo "answer afterwards: $output"
    [ "$output" = '{"result":"allow"}' ]
}

@test "the bridge's ACL denies a topic sent as an array or an object (topic[]=, topic[x]=), and keeps answering" {
    # the brackets URL-encoded, so that curl does not read them as a glob; Express's query parser decodes them
    for form in 'topic%5B%5D=%24SYS%2Fbats' 'topic%5Bx%5D=%24SYS%2Fbats' 'topic%5Blength%5D=9&topic%5B0%5D=%24SYS%2Fbats'; do
        run acl_answer "username=bats&clientid=bats&action=subscribe&${form}"
        echo "answer for ${form}: $output"
        [ "$output" = '{"result":"deny"}' ]
    done
    run acl_answer 'username=bats&clientid=bats&action=subscribe&topic=%24SYS%2Fbats'
    echo "answer afterwards: $output"
    [ "$output" = '{"result":"allow"}' ]
}
