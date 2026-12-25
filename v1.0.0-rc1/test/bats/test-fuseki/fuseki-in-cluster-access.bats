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
# Who reaches Fuseki from inside the cluster (#1370, helm/charts/fuseki/README.md):
# a pod that is no allowed client is refused, port 3030 answers only queries,
# and only a writer reaches port 3031. Each check runs curl in a pod of its own.

NAMESPACE=iff
REALM=iff
XANA_NAMESPACE=xana-pdt
CURL_IMAGE=curlimages/curl:8.11.1
READ="http://fuseki.${NAMESPACE}.svc.cluster.local:3030"
WRITE="http://fuseki.${NAMESPACE}.svc.cluster.local:3031"
QUERY='SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }'
GRAPH="urn:test:gh-1370"

# probe <namespace> <labels, or -> <curl args...>: what curl in a pod with
# those labels prints. The pod is not attached to: a curl answered within
# milliseconds ends before `kubectl run -i` attaches, and its output is lost.
# So the pod runs to its end, and its log is the answer.
# A new pod's first seconds: the NetworkPolicy may not admit it yet, so curl
# tries again while it gets no connection, for about 30 s. An HTTP answer of
# any status ends it; a pod that is refused ends with 000.
probe() {
    local ns=$1 labels=$2 name phase
    shift 2
    name="fuseki-probe-${BATS_TEST_NUMBER}-$RANDOM"
    local args=()
    [ "$labels" = "-" ] || args+=(--labels="$labels")
    # shellcheck disable=SC2016  # expanded by the pod's shell
    kubectl -n "$ns" run "$name" --image="$CURL_IMAGE" --restart=Never "${args[@]}" --command -- \
        sh -c 'for _ in 1 2 3 4 5 6 7 8 9 10; do
                   out=$(curl -s --connect-timeout 2 --max-time 10 "$@") && break
                   sleep 1
               done
               printf "%s" "$out"' probe "$@" >/dev/null
    for _ in $(seq 1 120); do
        phase=$(kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)
        case "$phase" in Succeeded|Failed) break ;; esac
        sleep 1
    done
    kubectl -n "$ns" logs "$name" 2>/dev/null || true
    kubectl -n "$ns" delete pod "$name" --wait=false >/dev/null 2>&1 || true
}

# status_from <namespace> <labels, or -> <curl args...>: the HTTP status a pod
# with those labels gets; 000 when the connection is refused or times out.
status_from() {
    local ns=$1 labels=$2
    shift 2
    probe "$ns" "$labels" -o /dev/null -w '%{http_code}' "$@" | tail -c 3
}

# answer_from <namespace> <labels> <curl args...>: what a pod with those labels is answered.
answer_from() {
    probe "$@"
}

# is <expected>...: the output is one of them; says what it was when not.
is() {
    local want
    for want in "$@"; do
        [ "$output" = "$want" ] && return 0
    done
    echo "expected $*, got '$output'"
    return 1
}

setup_file() {
    if ! kubectl get namespace "$XANA_NAMESPACE" >/dev/null 2>&1; then
        kubectl create namespace "$XANA_NAMESPACE" >/dev/null
        touch "${BATS_FILE_TMPDIR}/created-namespace"
    fi
}

teardown_file() {
    # The graph the writer test inserted.
    kubectl -n "$NAMESPACE" run "fuseki-cleanup-$RANDOM" --image="$CURL_IMAGE" --restart=Never --rm -i --quiet \
        --labels=fuseki-access=write --command -- \
        curl -s -o /dev/null -X POST "${WRITE}/${REALM}/update" --data-urlencode "update=DROP SILENT GRAPH <${GRAPH}>" \
        >/dev/null 2>&1 || true
    if [ -f "${BATS_FILE_TMPDIR}/created-namespace" ]; then
        kubectl delete namespace "$XANA_NAMESPACE" --wait=false >/dev/null 2>&1 || true
    fi
}

@test "a pod that is no allowed client is refused on both ports" {
    run status_from "$NAMESPACE" - -G "${READ}/${REALM}/sparql" --data-urlencode "query=${QUERY}"
    is 000
    run status_from "$NAMESPACE" - "${WRITE}/\$/ping"
    is 000
}

@test "a reader queries on port 3030" {
    run status_from "$NAMESPACE" fuseki-access=read -G "${READ}/${REALM}/sparql" --data-urlencode "query=${QUERY}"
    is 200
}

@test "an anonymous update on port 3030 is refused, by any route" {
    local insert="INSERT DATA { GRAPH <${GRAPH}> { <urn:a> <urn:b> <urn:c> } }"
    run status_from "$NAMESPACE" fuseki-access=read -X POST "${READ}/${REALM}/update" --data-urlencode "update=${insert}"
    is 403
    run status_from "$NAMESPACE" fuseki-access=read -X POST "${READ}/${REALM}/sparql" --data-urlencode "update=${insert}"
    is 400
    run status_from "$NAMESPACE" fuseki-access=read -X POST -H 'Content-Type: application/sparql-update' \
        "${READ}/${REALM}/sparql" --data-binary "$insert"
    is 415
    run status_from "$NAMESPACE" fuseki-access=read -X PUT -H 'Content-Type: text/turtle' \
        "${READ}/${REALM}/data?graph=${GRAPH}" --data-binary '<urn:a> <urn:b> <urn:c> .'
    is 403
    run status_from "$NAMESPACE" fuseki-access=read -X POST "${READ}/${REALM}" --data-urlencode "update=${insert}"
    is 403
    # Nothing of it was written.
    run answer_from "$NAMESPACE" fuseki-access=read -G "${READ}/${REALM}/sparql" \
        -H 'Accept: application/sparql-results+json' --data-urlencode "query=ASK { GRAPH <${GRAPH}> { ?s ?p ?o } }"
    echo "$output" | grep -q '"boolean" *: *false'
}

@test "a reader does not reach port 3031" {
    run status_from "$NAMESPACE" fuseki-access=read "${WRITE}/\$/ping"
    is 000
}

@test "a writer updates on port 3031" {
    run status_from "$NAMESPACE" fuseki-access=write -X POST "${WRITE}/${REALM}/update" \
        --data-urlencode "update=INSERT DATA { GRAPH <${GRAPH}> { <urn:a> <urn:b> <urn:c> } }"
    is 200 204
    run answer_from "$NAMESPACE" fuseki-access=read -G "${READ}/${REALM}/sparql" \
        -H 'Accept: application/sparql-results+json' --data-urlencode "query=ASK { GRAPH <${GRAPH}> { ?s ?p ?o } }"
    echo "$output" | grep -q '"boolean" *: *true'
}

@test "Fuseki's own port answers no pod, not even a writer" {
    local ip
    ip=$(kubectl -n "$NAMESPACE" get pod -l app=fuseki -o jsonpath='{.items[0].status.podIP}')
    run status_from "$NAMESPACE" fuseki-access=write "http://${ip}:3032/\$/ping"
    is 000
}

@test "XANA's backend in its namespace reads on port 3030 without a label of its own" {
    run status_from "$XANA_NAMESPACE" app.kubernetes.io/component=backend \
        -G "${READ}/${REALM}/sparql" --data-urlencode "query=${QUERY}"
    is 200
    run status_from "$XANA_NAMESPACE" app.kubernetes.io/component=backend "${WRITE}/\$/ping"
    is 000
}

@test "another pod in XANA's namespace is refused" {
    run status_from "$XANA_NAMESPACE" app.kubernetes.io/component=frontend \
        -G "${READ}/${REALM}/sparql" --data-urlencode "query=${QUERY}"
    is 000
}
