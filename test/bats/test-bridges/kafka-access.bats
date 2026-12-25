#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Kafka's listeners admit only the platform's own components and the listed
# clients (#1651, helm/README.md "Kafka Access on Upgrade"). Each check opens a
# connection to both listeners from a pod of its own. That every component of
# the platform still reaches Kafka shows in all the other suites.

NAMESPACE=iff
CLIENT_NAMESPACE=xana-pdt
OTHER_NAMESPACE=default
# the image the brokers run (kafka.toolsImage), so it is on the node already
KAFKA_IMAGE=quay.io/strimzi/kafka:0.45.1-kafka-3.9.0
BOOTSTRAP="my-cluster-kafka-bootstrap.${NAMESPACE}.svc.cluster.local"

# reach_from <namespace> <labels, or -> <port>: "reached" when a pod with those
# labels connects to the listener, "refused" otherwise. A new pod may be
# admitted only a moment after its start, so it tries again for ten seconds.
# The pod runs to its end and its log is the answer (see flink-access.bats).
reach_from() {
    local ns=$1 labels=$2 port=$3 name phase args=()
    name="kafka-probe-${BATS_TEST_NUMBER}-$RANDOM"
    [ "$labels" = "-" ] || args+=(--labels="$labels")
    # shellcheck disable=SC2016  # expanded by the pod's shell
    kubectl -n "$ns" run "$name" --image="$KAFKA_IMAGE" --restart=Never "${args[@]}" --command -- \
        bash -c 'for _ in 1 2 3 4 5 6 7 8 9 10; do
                     if timeout 2 bash -c "</dev/tcp/$1/$2" 2>/dev/null; then printf reached; exit 0; fi
                     sleep 1
                 done
                 printf refused' probe "$BOOTSTRAP" "$port" >/dev/null
    for _ in $(seq 1 120); do
        phase=$(kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)
        case "$phase" in Succeeded|Failed) break ;; esac
        sleep 1
    done
    kubectl -n "$ns" logs "$name" 2>/dev/null || true
    kubectl -n "$ns" delete pod "$name" --wait=false >/dev/null 2>&1 || true
}

is() {  # is <expected>: the output; says what it was when not
    [ "$output" = "$1" ] || { echo "expected $1, got '$output'"; return 1; }
}

setup_file() {
    if ! kubectl get namespace "$CLIENT_NAMESPACE" >/dev/null 2>&1; then
        kubectl create namespace "$CLIENT_NAMESPACE" >/dev/null
        touch "${BATS_FILE_TMPDIR}/created-namespace"
    fi
}

teardown_file() {
    if [ -f "${BATS_FILE_TMPDIR}/created-namespace" ]; then
        kubectl delete namespace "$CLIENT_NAMESPACE" --wait=false >/dev/null 2>&1 || true
    fi
}

@test "Strimzi's policy names the listeners' peers" {
    run kubectl -n "$NAMESPACE" get networkpolicy my-cluster-network-policy-kafka -o json
    [ "$status" -eq 0 ]
    for port in 9092 9093; do
        jq -e --argjson p "$port" '[.spec.ingress[] | select(any(.ports[]?; .port == $p)) | .from[]?]
            | any(.[]; .namespaceSelector.matchLabels["kubernetes.io/metadata.name"]? == "xana-pdt")' <<<"$output" \
            || { echo "port ${port} names no peers"; false; }
    done
}

@test "a pod of the platform's namespace reaches both listeners" {
    run reach_from "$NAMESPACE" - 9092
    is reached
    run reach_from "$NAMESPACE" - 9093
    is reached
}

@test "XANA's backend reaches both listeners" {
    run reach_from "$CLIENT_NAMESPACE" app.kubernetes.io/component=backend 9092
    is reached
    run reach_from "$CLIENT_NAMESPACE" app.kubernetes.io/component=backend 9093
    is reached
}

@test "another pod of XANA's namespace is refused" {
    run reach_from "$CLIENT_NAMESPACE" - 9092
    is refused
    run reach_from "$CLIENT_NAMESPACE" - 9093
    is refused
}

@test "a pod of another namespace is refused, even with the backend's label" {
    run reach_from "$OTHER_NAMESPACE" - 9092
    is refused
    run reach_from "$OTHER_NAMESPACE" app.kubernetes.io/component=backend 9092
    is refused
    run reach_from "$OTHER_NAMESPACE" - 9093
    is refused
}
