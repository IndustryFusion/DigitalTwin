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
# Flink's services are reachable only from the platform's own components
# (#1607, helm/charts/flink/README.md). Each check runs curl in a pod of its
# own; the watchdog and the connect-restarter run as Jobs of their CronJobs.

NAMESPACE=iff
CLIENT_NAMESPACE=xana-pdt
CURL_IMAGE=curlimages/curl:8.11.1
REST="http://flink-jobmanager-rest.${NAMESPACE}.svc.cluster.local:8081/overview"
GATEWAY="http://flink-sql-gateway.${NAMESPACE}.svc.cluster.local:9000/health"

# status_from <namespace> <labels, or -> <url>: the HTTP status a pod with
# those labels gets; 000 when it is refused. A new pod may be admitted only a
# moment after its start, so curl tries again while it gets no connection. The
# pod runs to its end and its log is the answer (see test-fuseki).
status_from() {
    local ns=$1 labels=$2 url=$3 name phase args=()
    name="flink-probe-${BATS_TEST_NUMBER}-$RANDOM"
    [ "$labels" = "-" ] || args+=(--labels="$labels")
    # shellcheck disable=SC2016  # expanded by the pod's shell
    kubectl -n "$ns" run "$name" --image="$CURL_IMAGE" --restart=Never "${args[@]}" --command -- \
        sh -c 'for _ in 1 2 3 4 5 6 7 8 9 10; do
                   code=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 2 --max-time 10 "$1") && break
                   sleep 1
               done
               printf "%s" "$code"' probe "$url" >/dev/null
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

# log_of_run <cronjob>: the log of one run of it
log_of_run() {
    local job="flink-access-$RANDOM"
    kubectl -n "$NAMESPACE" create job "$job" --from="cronjob/$1" >/dev/null
    for _ in $(seq 1 180); do
        [ -n "$(kubectl -n "$NAMESPACE" get job "$job" -o jsonpath='{.status.conditions[?(@.status=="True")].type}')" ] && break
        sleep 1
    done
    kubectl -n "$NAMESPACE" logs "job/$job" 2>&1 || true
    kubectl -n "$NAMESPACE" delete job "$job" --wait=false >/dev/null 2>&1 || true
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

@test "a pod that is none of the platform's components is refused on both services" {
    run status_from "$NAMESPACE" - "$REST"
    is 000
    run status_from "$NAMESPACE" - "$GATEWAY"
    is 000
}

@test "a component that submits is answered on both services" {
    run status_from "$NAMESPACE" flink-access=submit "$REST"
    is 200
    run status_from "$NAMESPACE" flink-access=submit "$GATEWAY"
    is 200
}

@test "a component that reads is answered on the REST service only" {
    run status_from "$NAMESPACE" flink-access=rest "$REST"
    is 200
    run status_from "$NAMESPACE" flink-access=rest "$GATEWAY"
    is 000
}

@test "a listed client of another namespace is answered on the REST service only, and the label alone does not count there" {
    run status_from "$CLIENT_NAMESPACE" app.kubernetes.io/component=backend "$REST"
    is 200
    run status_from "$CLIENT_NAMESPACE" app.kubernetes.io/component=backend "$GATEWAY"
    is 000
    run status_from "$CLIENT_NAMESPACE" flink-access=submit "$REST"
    is 000
}

@test "the watchdog and the connect-restarter reach Flink" {
    for cronjob in platform-watchdog kafka-connect-restart; do
        run log_of_run "$cronjob"
        [ -n "$output" ] || { echo "${cronjob}: no log"; false; }
        [[ "$output" != *"Flink does not answer"* ]] || { echo "${cronjob}: $output"; false; }
    done
}
