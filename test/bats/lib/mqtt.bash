#!/usr/bin/env bats
# Copyright (c) 2023 Intel Corporation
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


MQTT_SERVICE=mqtt-service
MQTT_SERVICE_PORT=1883

mqtt_setup_service() {
  pod=$(kubectl -n ${NAMESPACE} get pods -l ${EMQX_LABEL} -o jsonpath='{.items[0].metadata.name}')
  exec stdbuf -oL kubectl -n ${NAMESPACE} port-forward $pod 1883:1883 &
  # The port-forward starts in the background: wait until it accepts
  # connections, or an agent started right after finds the port closed.
  for _ in $(seq 1 30); do
    (echo > /dev/tcp/127.0.0.1/1883) 2>/dev/null && return 0
    sleep 1
  done
  echo "# port-forward to ${pod}:1883 not ready after 30 s" >&3
  return 1
}

mqtt_delete_service() {
    killall kubectl
}
# mqtt_publish <mosquitto_pub option>...: returns when the broker has the
# message. With QoS 0 mosquitto_pub is done once it has written it, and a
# port-forward that is stopped right after can take it along (#1231).
mqtt_publish() {
    timeout 30 mosquitto_pub -q 1 "$@"
}
