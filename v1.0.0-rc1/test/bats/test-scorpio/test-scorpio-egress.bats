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
# Where the context broker may connect to on the running platform (#1417,
# openspec helm/context-broker-egress, helm/charts/scorpio/README.md "Egress").
#
# Two HTTP servers wait behind a Service each: `allowed` carries the labels of
# XANA's backend in XANA's namespace, a notification target of the policy;
# `other` is any other pod. Two subscriptions on one entity type name one
# server each, so every change of an entity notifies both. That `allowed` gets
# its notification proves that the broker sent them; that `other` gets it only
# while the policy is removed proves that the policy keeps it away.
# Notifications over MQTT: test-scorpio-mqtt-subscriptions.bats.

NAMESPACE=iff
XANA_NAMESPACE=xana-pdt
USER_SECRET=secret/credential-iff-realm-user-iff
USER=realm_user
CLIENT_ID=scorpio
KEYCLOAK_URL=http://keycloak.local/auth/realms
BROKER=http://ngsild.local/ngsi-ld/v1
CONTEXT=https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld
POLICY=scorpio-all-in-one-runner-egress
SERVER_IMAGE=python:3.12-alpine
CURL_IMAGE=curlimages/curl:8.11.1
PORT=8000                       # of XANA's backend in the policy
METADATA=169.254.169.254
METADATA_PORT=18080             # 80 is taken by the ingress controller on every k3s node
ALLOWED=egress-test-allowed     # pod and Service of each server
OTHER=egress-test-other
NODE_SERVER=egress-test-metadata
COPY=egress-test-copy           # a copy of the policy for a test pod
LIMIT=90                        # seconds to wait for anything that should happen

# Answers every request with 204 and prints its method, path and the entity it names.
SERVER='
import http.server, re, sys
class Server(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        print(self.command, self.path, *sorted(set(re.findall(r"urn:egress-test:[\w-]+", body))), flush=True)
        self.send_response(204); self.end_headers()
    do_GET = do_POST = answer
http.server.ThreadingHTTPServer((sys.argv[1], int(sys.argv[2])), Server).serve_forever()'

token() {
    local password
    password=$(kubectl -n "${NAMESPACE}" get "${USER_SECRET}" -o jsonpath='{.data.password}' | base64 -d)
    curl -s -d "client_id=${CLIENT_ID}" -d "username=${USER}" -d "password=${password}" -d 'grant_type=password' \
        "${KEYCLOAK_URL}/${NAMESPACE}/protocol/openid-connect/token" | jq -r .access_token
}

# api <method> <path> [body]: the answer's body, then its status on a line of its own
api() {
    local args=(-s -m 30 -w '\n%{http_code}' -X "$1" -H "Authorization: Bearer $(token)")
    [ $# -lt 3 ] || args+=(-H 'Content-Type: application/ld+json' -d "$3")
    curl "${args[@]}" "${BROKER}/$2"
}

# serve <namespace> <name> [label]: a server and a Service of the same name in front of it
serve() {
    kubectl -n "$1" run "$2" --image="${SERVER_IMAGE}" --restart=Never --labels="egress-test=$2${3:+,$3}" --port="${PORT}" \
        --command -- python -u -c "${SERVER}" 0.0.0.0 "${PORT}" >/dev/null
    kubectl -n "$1" expose pod "$2" --port="${PORT}" >/dev/null
    kubectl -n "$1" wait --for=condition=Ready "pod/$2" --timeout=180s >/dev/null
}

allowed_got() { kubectl -n "${XANA_NAMESPACE}" logs "${ALLOWED}"; }
other_got() { kubectl -n "${NAMESPACE}" logs "${OTHER}"; }

# change: creates an entity of the subscribed type and prints its id
change() {
    local id answer
    id="urn:egress-test:${RANDOM}-${RANDOM}"
    echo "${id}" >> "${BATS_FILE_TMPDIR}/entities"
    answer=$(api POST entities/ "$(jq -n --arg id "${id}" --arg type "$(cat "${BATS_FILE_TMPDIR}/type")" --arg ctx "${CONTEXT}" \
        '{"@context": $ctx, id: $id, type: $type, "https://industry-fusion.com/types/v0.9/state": {type: "Property", value: "ON"}}')")
    [ "$(tail -1 <<<"${answer}")" = 201 ] || { echo "the entity was not created: ${answer}" >&2; return 1; }
    echo "${id}"
}

# subscribe <name> <uri>
subscribe() {
    local answer
    answer=$(api POST subscriptions/ "$(jq -n --arg id "urn:egress-test:subscription-$1" --arg uri "$2" \
        --arg type "$(cat "${BATS_FILE_TMPDIR}/type")" --arg ctx "${CONTEXT}" \
        '{"@context": $ctx, id: $id, type: "Subscription", entities: [{type: $type}],
          notification: {endpoint: {uri: $uri, accept: "application/json"}}}')")
    [ "$(tail -1 <<<"${answer}")" = 201 ] || { echo "subscription $1 was not created: ${answer}" >&2; return 1; }
}

# failed: how many notifications of the subscription for the other pod failed
failed() {
    api GET subscriptions/urn:egress-test:subscription-other | sed '$d' | jq -r '.notification.timesFailed // 0'
}

# until_true <command...>: repeats it, with a change of an entity before each
# try, until it succeeds. A new subscription and a changed policy need a moment.
until_true() {
    local end=$((SECONDS + LIMIT))
    while [ "${SECONDS}" -lt "${end}" ]; do
        change > "${BATS_FILE_TMPDIR}/last"
        sleep 3
        if "$@"; then return 0; fi
    done
    echo "not within ${LIMIT} s: $*"
    return 1
}

got_last() { "$1" | grep -qF "$(cat "${BATS_FILE_TMPDIR}/last")"; }
failed_above() { [ "$(failed)" -gt "$1" ]; }

# restore_policy: the policy as it was before a test removed it
restore_policy() {
    local saved="${BATS_FILE_TMPDIR}/policy.json"
    [ -s "${saved}" ] || return 0
    kubectl -n "${NAMESPACE}" get networkpolicy "${POLICY}" >/dev/null 2>&1 || kubectl create -f "${saved}" >/dev/null
}

# probe <label value> <url>: the HTTP status curl gets in a pod with that
# label, on the node of the metadata server; 000 without a connection. It
# waits first: a policy takes hold a moment after a new pod has started.
probe() {
    local name="egress-test-probe-${RANDOM}" phase
    # shellcheck disable=SC2016  # expanded by the pod's shell
    kubectl -n "${NAMESPACE}" run "${name}" --image="${CURL_IMAGE}" --restart=Never --labels="egress-test=$1" \
        --overrides="{\"spec\": {\"nodeName\": \"$(cat "${BATS_FILE_TMPDIR}/node")\"}}" --command -- \
        sh -c 'sleep 15; curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 -m 10 "$0" || true' "$2" >/dev/null
    for _ in $(seq 1 120); do
        phase=$(kubectl -n "${NAMESPACE}" get pod "${name}" -o jsonpath='{.status.phase}' 2>/dev/null || true)
        case "${phase}" in Succeeded|Failed) break ;; esac
        sleep 1
    done
    kubectl -n "${NAMESPACE}" logs "${name}" | tail -c 3
    kubectl -n "${NAMESPACE}" delete pod "${name}" --wait=false >/dev/null 2>&1 || true
}

setup_file() {
    echo "https://industry-fusion.com/types/v0.9/egress_test_${RANDOM}" > "${BATS_FILE_TMPDIR}/type"
    # an earlier suite may still be deleting the namespace it had created
    if [ "$(kubectl get namespace "${XANA_NAMESPACE}" -o jsonpath='{.status.phase}' 2>/dev/null)" = Terminating ]; then
        kubectl wait --for=delete "namespace/${XANA_NAMESPACE}" --timeout=180s >/dev/null
    fi
    if ! kubectl get namespace "${XANA_NAMESPACE}" >/dev/null 2>&1; then
        kubectl create namespace "${XANA_NAMESPACE}" >/dev/null
        touch "${BATS_FILE_TMPDIR}/created-namespace"
    fi
    # Only the label the policy selects: without XANA's other labels, XANA's
    # own Service never sends this pod a request.
    serve "${XANA_NAMESPACE}" "${ALLOWED}" app.kubernetes.io/component=backend
    serve "${NAMESPACE}" "${OTHER}"
    subscribe allowed "http://${ALLOWED}.${XANA_NAMESPACE}.svc.cluster.local:${PORT}/notify"
    subscribe other "http://${OTHER}.${NAMESPACE}.svc.cluster.local:${PORT}/notify"
}

teardown() {
    restore_policy
}

teardown_file() {
    local id
    restore_policy
    api DELETE subscriptions/urn:egress-test:subscription-allowed >/dev/null || true
    api DELETE subscriptions/urn:egress-test:subscription-other >/dev/null || true
    while read -r id; do api DELETE "entities/${id}" >/dev/null || true; done < "${BATS_FILE_TMPDIR}/entities"
    kubectl -n "${XANA_NAMESPACE}" delete pod,service "${ALLOWED}" --wait=false >/dev/null 2>&1 || true
    kubectl -n "${NAMESPACE}" delete pod,service "${OTHER}" --wait=false >/dev/null 2>&1 || true
    kubectl -n "${NAMESPACE}" delete networkpolicy "${COPY}" --ignore-not-found >/dev/null 2>&1 || true
    # waits, so that the pod takes the address off its node
    kubectl -n "${NAMESPACE}" delete pod "${NODE_SERVER}" --ignore-not-found --timeout=60s >/dev/null 2>&1 || true
    if [ -f "${BATS_FILE_TMPDIR}/created-namespace" ]; then
        kubectl delete namespace "${XANA_NAMESPACE}" --wait=false >/dev/null 2>&1 || true
    fi
}

@test "the policy is installed for the broker's pod" {
    selector=$(kubectl -n "${NAMESPACE}" get networkpolicy "${POLICY}" -o json \
        | jq -r '.spec.podSelector.matchLabels | to_entries | map("\(.key)=\(.value)") | join(",")')
    [ -n "${selector}" ]
    [ "$(kubectl -n "${NAMESPACE}" get pod -l "${selector}" -o name | grep -c scorpio-all-in-one-runner)" -ge 1 ]
}

@test "the documented check shows that the cluster enforces the policy" {
    # helm/charts/scorpio/README.md, "What the protection depends on": Alerta's Service, from the broker's own pod
    check() {
        kubectl -n "${NAMESPACE}" exec deploy/scorpio-all-in-one-runner -- \
            curl -s -o /dev/null -m 10 -w '%{http_code}' http://alerta:8080/ 2>/dev/null
    }
    run check
    echo "the check printed ${output}"
    [ "${output}" = 000 ]
}

@test "the other pod answers a pod that isn't the broker" {
    # so its silence in the next tests is not its own fault
    kubectl -n "${NAMESPACE}" run "egress-test-client-${RANDOM}" --image="${CURL_IMAGE}" --restart=Never --command -- \
        curl -s --retry 10 --retry-all-errors --retry-delay 1 "http://${OTHER}.${NAMESPACE}.svc.cluster.local:${PORT}/client" >/dev/null
    for _ in $(seq 1 "${LIMIT}"); do
        ! other_got | grep -qx 'GET /client' || break
        sleep 1
    done
    run other_got
    kubectl -n "${NAMESPACE}" get pod -o name | grep egress-test-client | xargs -r kubectl -n "${NAMESPACE}" delete --wait=false >/dev/null
    [[ "${output}" == *"GET /client"* ]]
}

@test "XANA's backend is notified, another pod never, and the subscription shows the failure" {
    until_true got_last allowed_got
    until_true failed_above 0
    run other_got
    echo "the other pod got: ${output}"
    [[ "${output}" != *"/notify"* ]]
    run api GET subscriptions/urn:egress-test:subscription-other
    echo "# the blocked subscription: $(sed '$d' <<<"${output}" | jq -c '.notification | {status, timesFailed, lastFailure}')" >&3
    [ "$(sed '$d' <<<"${output}" | jq -r .notification.status)" = failed ]
    [ "$(sed '$d' <<<"${output}" | jq -r '.notification.lastFailure // ""')" != "" ]
}

@test "without the policy the other pod is notified, with it no more: the policy keeps it away" {
    kubectl -n "${NAMESPACE}" get networkpolicy "${POLICY}" -o json \
        | jq 'del(.status, .metadata.uid, .metadata.resourceVersion, .metadata.creationTimestamp, .metadata.generation, .metadata.managedFields)' \
        > "${BATS_FILE_TMPDIR}/policy.json"
    [ "$(jq -r .kind "${BATS_FILE_TMPDIR}/policy.json")" = NetworkPolicy ]
    kubectl -n "${NAMESPACE}" delete networkpolicy "${POLICY}" >/dev/null
    until_true got_last other_got
    echo "# without the policy the other pod got: $(other_got | grep /notify | tail -1)" >&3

    restore_policy
    until_true failed_above "$(failed)"
    before=$(other_got | grep -c /notify)
    until_true got_last allowed_got
    sleep 5
    [ "$(other_got | grep -c /notify)" = "${before}" ]
}

@test "the metadata address is blocked for a pod under the broker's policy, and reachable for one without it" {
    # The address, on a node for the time of this test, with a server on it.
    kubectl get node -o jsonpath='{.items[0].metadata.name}' > "${BATS_FILE_TMPDIR}/node"
    kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: ${NODE_SERVER}, namespace: ${NAMESPACE}}
spec:
  nodeName: $(cat "${BATS_FILE_TMPDIR}/node")
  hostNetwork: true
  restartPolicy: Never
  terminationGracePeriodSeconds: 20
  containers:
  - name: server
    image: ${SERVER_IMAGE}
    securityContext: {capabilities: {add: [NET_ADMIN]}}
    env:
    - {name: SERVER, value: $(jq -Rs . <<<"${SERVER}")}
    command: [sh, -c]
    args:
    - |
      ip addr add ${METADATA}/32 dev lo || exit 1
      trap 'kill \$server; ip addr del ${METADATA}/32 dev lo; exit 0' TERM INT
      python -u -c "\$SERVER" ${METADATA} ${METADATA_PORT} & server=\$!
      wait \$server
EOF
    kubectl -n "${NAMESPACE}" wait --for=condition=Ready "pod/${NODE_SERVER}" --timeout=180s >/dev/null
    # The broker's own rules, for a pod with a label of this test.
    kubectl -n "${NAMESPACE}" get networkpolicy "${POLICY}" -o json \
        | jq --arg name "${COPY}" '{apiVersion, kind, metadata: {name: $name, namespace: .metadata.namespace},
                spec: (.spec | .podSelector = {matchLabels: {"egress-test": "restricted"}})}' \
        | kubectl apply -f - >/dev/null
    free=$(probe free "http://${METADATA}:${METADATA_PORT}/")
    restricted=$(probe restricted "http://${METADATA}:${METADATA_PORT}/")
    echo "# the metadata address answers a pod without the policy with ${free}, one with it with ${restricted}" >&3
    [ "${free}" = 204 ]
    [ "${restricted}" = 000 ]
}
