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

# Kafka through kubefwd, for the suites that start it themselves (#1510).
#
# A Kafka client needs two names: the bootstrap address, and the broker's own
# name, which the bootstrap address hands out. kubefwd writes both to
# /etc/hosts and takes its entries out when it ends. A kubefwd that is started
# while the last one still ends can lose a name to it, and then no client gets
# further than the bootstrap address. So a stop waits for the end, a start
# waits for both names, and starts again when one doesn't come.
#
# With DEBUG=true kubefwd is up already: it is neither started nor stopped.
: "${KUBEFWD_KAFKA_ENDPOINTS:=my-cluster-kafka-bootstrap:9092 my-cluster-nodes-0.my-cluster-kafka-brokers.iff.svc:9092}"
: "${KUBEFWD_ATTEMPTS:=3}"
: "${KUBEFWD_ATTEMPT_TIMEOUT:=40}"   # seconds
if [ -z "${SELF_HOSTED_RUNNER}" ]; then
    : "${SUDO=sudo -E}"
fi
KUBEFWD_WAIT_SCRIPT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../../wait-for-kubefwd.sh"

kubefwd_kafka_start() {
    local attempt
    for attempt in $(seq 1 "${KUBEFWD_ATTEMPTS}"); do
        if [ "${DEBUG}" != "true" ]; then
            # shellcheck disable=SC2086  # SUDO is a command with its option, or nothing
            (exec ${SUDO} kubefwd -n iff -l app.kubernetes.io/name=kafka svc >/dev/null 2>&1 3>&-) &
        fi
        # shellcheck disable=SC2086  # one word per endpoint
        if bash "${KUBEFWD_WAIT_SCRIPT}" "${KUBEFWD_ATTEMPT_TIMEOUT}" ${KUBEFWD_KAFKA_ENDPOINTS}; then
            return 0
        fi
        echo "# kubefwd, attempt ${attempt} of ${KUBEFWD_ATTEMPTS}: Kafka is not forwarded"
        kubefwd_kafka_stop
        [ "${DEBUG}" != "true" ] || break
    done
    return 1
}

# Returns when kubefwd has ended, and with it its entries in /etc/hosts.
kubefwd_kafka_stop() {
    [ "${DEBUG}" != "true" ] || return 0
    # shellcheck disable=SC2086
    ${SUDO} killall kubefwd 2>/dev/null || return 0
    for _ in $(seq 1 50); do
        pgrep -x kubefwd >/dev/null || return 0
        sleep 0.2
    done
    echo "# kubefwd has not ended within 10 s"
}
