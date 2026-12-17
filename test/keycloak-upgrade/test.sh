#!/bin/bash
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
# The upgrade from Keycloak 25.0.0 and the way back, as helm/README.md describes them
# (Keycloak on Upgrade and Rollback; openspec helm/keycloak-upgrade).
#
#   test.sh            on a FRESH k3d cluster with the local registry k3d-iff.localhost:12345
#
# It installs the first part of the platform (PostgreSQL, Keycloak, its operator) from the
# last commit with Keycloak 25.0.0, signs in users and a device, upgrades operators and
# chart to this checkout, compares, and goes back with the dump. It changes the cluster it
# runs on and /etc/hosts (setup-local-ingress.sh): for a CI runner, never for a platform
# in use, which it refuses.

set -euo pipefail

# the last commit on main with Keycloak 25.0.0
OLD_COMMIT=${OLD_COMMIT:-8d24290940b393c7b6d2419febc1a14a65bde4fa}
OLD_IMAGE_TAG=upgrade-25
NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=http://keycloak.local/auth

NEW=$(cd "$(dirname "$0")/../.." && pwd)
WORK=$(mktemp -d)
OLD="${WORK}/old"

trap 'echo "FAIL: line ${LINENO}: ${BASH_COMMAND}" >&2' ERR
set -E  # the trap also in functions
step() { printf '\n=== %s  %s\n' "$(date +%T)" "$*"; }
fail() {
    echo "FAIL: $*" >&2
    kubectl -n "${NAMESPACE}" get keycloak,keycloakrealmimport,pods,jobs 2>&1 | tail -40 >&2 || true
    kubectl -n "${NAMESPACE}" get keycloak keycloak -o json 2> /dev/null | jq -c .status.conditions >&2 || true
    kubectl -n "${NAMESPACE}" logs deployment/keycloak-operator --tail=400 2>&1 | grep -E "ERROR|WARN|Caused|Exception" | cut -c1-500 | tail -25 >&2 || true
    # every operator pod: a crashing one is not the one the deployment's log shows
    local p
    for p in $(kubectl -n "${NAMESPACE}" get pods -l app.kubernetes.io/name=keycloak-operator -o name); do
        echo "--- ${p}" >&2
        kubectl -n "${NAMESPACE}" logs "${p}" --previous --tail=200 2>&1 | grep -vE '^\s+at ' | cut -c1-600 | tail -40 >&2 || true
    done
    kubectl -n "${NAMESPACE}" get statefulset keycloak -o jsonpath='{.spec.template.spec.containers[0].args}' >&2 || true
    kubectl -n "${NAMESPACE}" logs keycloak-0 --tail=60 >&2 || true
    kubectl -n "${NAMESPACE}" logs keycloak-0 --tail=60 --previous >&2 || true
    exit 1
}
expect() {  # expect <what> <actual> <expected>
    [ "$2" = "$3" ] || fail "$1: got '$2', expected '$3'"
    echo "ok: $1"
}

if kubectl get namespace "${NAMESPACE}" > /dev/null 2>&1; then
    echo "ERROR: this cluster has a namespace ${NAMESPACE} already; the test needs a fresh cluster" >&2
    exit 1
fi

secret_value() {  # secret_value <secret> <key>
    kubectl -n "${NAMESPACE}" get "secret/$1" -o jsonpath="{.data.$2}" | base64 -d
}
token() {  # token <realm> <form field=value>...: the token endpoint's answer
    local realm=$1 args=() f
    shift
    for f in "$@"; do args+=(--data-urlencode "${f}"); done
    curl -s -X POST "${KEYCLOAK_URL}/realms/${realm}/protocol/openid-connect/token" "${args[@]}"
}
claims() {  # claims: the payload of the access token in the answer on stdin
    jq -c '.access_token // "." | split(".")[1] // "" | gsub("-"; "+") | gsub("_"; "/") | @base64d | (fromjson? // {})'
}
api() {  # api <path>: the admin API with the master realm's admin
    local t
    t=$(token master grant_type=password client_id=admin-cli "username=$(secret_value keycloak-initial-admin username)" \
        "password=$(secret_value keycloak-initial-admin password)" | jq -r '.access_token // empty')
    curl -sf -H "Authorization: Bearer ${t}" "${KEYCLOAK_URL}/admin/realms/${REALM}$1"
}
user_token() {  # user_token <client>: realm_user's password sign-in
    token "${REALM}" grant_type=password "client_id=$1" username=realm_user \
        "password=$(secret_value credential-iff-realm-user-iff password)"
}
device_refresh() {  # device_refresh <answer of the token endpoint> <device id>: as NgsildAgent renews its token
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        -d client_id=device -d grant_type=refresh_token -d audience=device \
        --data-urlencode "refresh_token=$(jq -r .refresh_token <<<"$1")" \
        --data-urlencode "orig_token=$(jq -r .access_token <<<"$1")" \
        -H "X-GatewayID: gateway-1" -H "X-DeviceID: $2" -H 'X-SubDeviceIDs: "[]"'
}
until_serving() {  # until_serving <seconds>: waits until Keycloak answers steadily, users and the admin API
    local end=$((SECONDS + $1)) good=0
    # the operator restarts Keycloak after the realm import, and after a change of its
    # resource: one good answer may still come from the server that is about to stop
    until [ "${good}" -ge 6 ]; do
        if [ -n "$(user_token scorpio | jq -r '.access_token // empty' 2> /dev/null)" ] \
            && [ -n "$(api '/users?username=realm_user&exact=true' 2> /dev/null | jq -r '.[0].id // empty' 2> /dev/null)" ]; then
            good=$((good + 1))
        else
            good=0
        fi
        [ "${SECONDS}" -lt "${end}" ] || fail "no steady sign-in and admin API within $1 s"
        sleep 5
    done
}
server_version() {
    kubectl -n "${NAMESPACE}" logs keycloak-0 | grep -oE 'Keycloak [0-9]+\.[0-9]+\.[0-9]+' | tail -1 | cut -d' ' -f2
}
state() {  # what an upgrade must keep: users, their roles, every client's secret, the realm roles
    local users clients
    users=$(api '/users?max=200' | jq -c '[.[] | {id, username, email, enabled}] | sort_by(.username)')
    clients=$(api '/clients' | jq -c '[.[] | {id, clientId, secret, redirectUris, publicClient}] | sort_by(.clientId)')
    jq -n -S --argjson users "${users}" --argjson clients "${clients}" \
        --argjson roles "$(api /roles | jq -c '[.[].name] | sort')" '{$users, $clients, $roles}'
    local id
    for id in $(jq -r '.[].id' <<<"${users}"); do
        api "/users/${id}/role-mappings" | jq -S -c --arg id "${id}" \
            '{user: $id, realm: ([.realmMappings[]?.name] | sort), clients: (.clientMappings // {} | map_values([.mappings[].name] | sort))}'
    done
}
client_credentials() {  # every client with a Secret signs in with it
    local s id
    for s in xana xana-user-admin ngsild-updates kms-deployer fuseki; do
        id=$(kubectl -n "${NAMESPACE}" get "secret/keycloak-client-secret-${s}" -o json \
            | jq -r --arg s "${s}" '(.data.CLIENT_ID // "") | if . == "" then $s else @base64d end')
        [ -n "$(token "${REALM}" grant_type=client_credentials "client_id=${id}" \
            "client_secret=$(secret_value "keycloak-client-secret-${s}" CLIENT_SECRET)" | jq -r '.access_token // empty')" ] \
            || fail "client ${id} gets no token with its Secret"
    done
    echo "ok: every client gets a token with its Secret"
}
xana_admin_status() {  # the admin API's answer to XANA's client for user management
    local t
    t=$(token "${REALM}" grant_type=client_credentials client_id=xana-user-admin \
        "client_secret=$(secret_value keycloak-client-secret-xana-user-admin CLIENT_SECRET)" | jq -r .access_token)
    curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${t}" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/ui-ext/available-roles/users/$1?first=0&max=100&search=Factory"
}
install() {  # install <tree> <install-platform.sh arguments...>
    local tree=$1
    shift
    (cd "${tree}/test" && bash ./install-platform.sh -l "$@")
}

base_operators() {  # base_operators <tree>: the operators the platform's first part needs, in the tree's versions
    local version certs pg
    version=$(sed -n 's/^export KEYCLOAK_VERSION=//p' "$1/helm/env.sh")
    certs=$(sed -n 's/^export CERT_MANAGER_VERSION="\(.*\)"$/\1/p' "$1/helm/env.sh")
    pg=$(sed -n 's/^export POSTGRES_OPERATOR_VERSION="\(.*\)"$/\1/p' "$1/helm/env.sh")
    kubectl create namespace "${NAMESPACE}"
    for crd in keycloaks keycloakrealmimports; do
        kubectl -n "${NAMESPACE}" apply -f "https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/${version}/kubernetes/${crd}.k8s.keycloak.org-v1.yml"
    done
    kubectl -n "${NAMESPACE}" apply -f "https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/${version}/kubernetes/kubernetes.yml"
    kubectl apply -f "https://github.com/cert-manager/cert-manager/releases/download/v${certs}/cert-manager.yaml"
    kubectl -n cert-manager wait --timeout=300s --for=condition=available deployment --all
    git clone -q --depth=1 -b "${pg}" https://github.com/zalando/postgres-operator.git "${WORK}/postgres-operator"
    helm -n "${NAMESPACE}" upgrade --install postgres-operator "${WORK}/postgres-operator/charts/postgres-operator" --wait --timeout 5m
}

# ---------------------------------------------------------------------------
step "Keycloak 25.0.0 from ${OLD_COMMIT}"
git -C "${NEW}" fetch -q --depth=1 origin "${OLD_COMMIT}"
mkdir -p "${OLD}"
git -C "${NEW}" archive "${OLD_COMMIT}" | tar -x -C "${OLD}"
cp "${NEW}/helm/helmfile" "${OLD}/helm/helmfile"
sed -i "s/^DOCKER_TAG=.*/DOCKER_TAG=${OLD_IMAGE_TAG}/" "${OLD}/.env"
new_image="k3d-iff.localhost:12345/ibn40/keycloak:$(sed -n 's/^DOCKER_TAG=//p' "${NEW}/.env")"
docker build -q -t "${new_image}" "${NEW}/Keycloak"
docker push -q "${new_image}"
grep -qx 'export KEYCLOAK_VERSION=25.0.0' "${OLD}/helm/env.sh" || fail "${OLD_COMMIT} does not have Keycloak 25.0.0"
old_image="k3d-iff.localhost:12345/ibn40/keycloak:${OLD_IMAGE_TAG}"
docker build -q -t "${old_image}" "${OLD}/Keycloak"
docker push -q "${old_image}"
base_operators "${OLD}"
install "${OLD}" -c apply -t order=first
bash "${NEW}/test/setup-local-ingress.sh"
kubectl -n "${NAMESPACE}" wait --for=condition=Done keycloakrealmimport/iff-keycloak-realm-import --timeout=1200s
until_serving 1200
expect "the server before the upgrade" "$(server_version)" 25.0.0

step "Sign-ins before the upgrade"
device=$(device_refresh "$(user_token device)" device-1)
expect "the device is onboarded" "$(claims <<<"${device}" | jq -r .device_id)" device-1
offline=$(user_token scorpio)
realm_user=$(api '/users?username=realm_user&exact=true' | jq -r '.[0].id')
issuer=$(claims <<<"${offline}" | jq -r .iss)
client_credentials
state > "${WORK}/before"

step "Step 2 of the README: the dump"
bash "${NEW}/helm/keycloak-db.sh" dump "${WORK}/keycloak-25.dump"
noted=$(kubectl -n "${NAMESPACE}" get keycloak keycloak -o jsonpath='{.spec.image}')
expect "the image noted for the way back" "${noted}" "${old_image}"

step "Step 3: the operators; the old Keycloak resource under the new operator"
(cd "${NEW}/helm" && bash ./install_operators.sh keycloak)
kubectl -n "${NAMESPACE}" rollout status deployment/keycloak-operator --timeout=300s
# the operator has seen the resource once it is done with it
kubectl -n "${NAMESPACE}" wait --for=condition=Ready keycloak/keycloak --timeout=420s || fail "Keycloak is not Ready under the new operator"
until_serving 600
expect "the server is still the old one" "$(server_version)" 25.0.0
device=$(device_refresh "${device}" ignored)
expect "the device renews its token meanwhile" "$(claims <<<"${device}" | jq -r .device_id)" device-1

step "Step 3: the chart"
install "${NEW}" -c apply -t app=keycloak || fail "the chart's upgrade failed"
until_serving 600
version=$(sed -n 's/^export KEYCLOAK_VERSION=//p' "${NEW}/helm/env.sh")
expect "the server after the upgrade" "$(server_version)" "${version}"
log=$(kubectl -n "${NAMESPACE}" logs job/keycloak-xana-identity --all-containers)
grep -q 'ERROR' <<<"${log}" && fail "the Job reports an error: $(grep ERROR <<<"${log}")"
grep -q "every client's tokens carry sub, checked" <<<"${log}" || fail "the Job did not check the clients"
grep -q "users change only their password, checked" <<<"${log}" || fail "the Job did not check what users may do with their account"

step "What the upgrade keeps"
state > "${WORK}/after"
diff "${WORK}/before" "${WORK}/after" || fail "users, roles or clients changed"
echo "ok: users, role mappings, clients and their secrets are unchanged"
client_credentials
device=$(device_refresh "${device}" ignored)
expect "the device goes on without a new onboarding" "$(claims <<<"${device}" | jq -c '[.device_id, .gateway]')" '["device-1","gateway-1"]'
expect "its token names the user" "$(claims <<<"${device}" | jq -r .sub)" "${realm_user}"
offline=$(token "${REALM}" grant_type=refresh_token client_id=scorpio "refresh_token=$(jq -r .refresh_token <<<"${offline}")")
expect "a tool's offline token from before is renewed" "$(claims <<<"${offline}" | jq -r .sub)" "${realm_user}"
expect "the issuer is unchanged" "$(claims <<<"${offline}" | jq -r .iss)" "${issuer}"
expect "XANA's user management reaches the admin API" "$(xana_admin_status "${realm_user}")" 200

step "The way back"
kubectl -n "${NAMESPACE}" patch keycloak keycloak --type merge -p '{"spec":{"instances":0}}'
if bash "${NEW}/helm/keycloak-db.sh" restore "${WORK}/keycloak-25.dump" > "${WORK}/refused" 2>&1; then
    # the pod may be gone already; otherwise the restore must refuse
    grep -q 'is back to the state' "${WORK}/refused" || fail "the restore neither worked nor refused"
    echo "note: Keycloak stopped before the refusal could be seen"
else
    grep -q 'Keycloak runs' "${WORK}/refused" || fail "the restore failed for another reason: $(cat "${WORK}/refused")"
    echo "ok: no restore under a running server"
    kubectl -n "${NAMESPACE}" wait --for=delete pod/keycloak-0 --timeout=300s
    bash "${NEW}/helm/keycloak-db.sh" restore "${WORK}/keycloak-25.dump"
fi
kubectl -n "${NAMESPACE}" patch keycloak keycloak --type merge -p '{"spec":{"bootstrapAdmin":null}}'
kubectl -n "${NAMESPACE}" apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/25.0.0/kubernetes/kubernetes.yml
kubectl -n "${NAMESPACE}" rollout status deployment/keycloak-operator --timeout=240s || fail "the old operator does not start"
kubectl -n "${NAMESPACE}" patch keycloak keycloak --type merge -p "{\"spec\":{\"instances\":1,\"image\":\"${noted}\"}}"
# the server itself: the old operator does not report the resource as Ready (it wants to create
# the chart's Secret keycloak-initial-admin, as the new one does)
kubectl -n "${NAMESPACE}" wait --for=jsonpath='{.status.readyReplicas}'=1 statefulset/keycloak --timeout=600s || fail "Keycloak does not start on the way back"
until_serving 600
install "${OLD}" -c apply -t app=keycloak
until_serving 600
expect "the server after the way back" "$(server_version)" 25.0.0
state > "${WORK}/back"
diff "${WORK}/before" "${WORK}/back" || fail "the way back lost users, roles or clients"
echo "ok: users, role mappings, clients and their secrets are as before the upgrade"
device=$(device_refresh "${device}" ignored)
expect "the device goes on" "$(claims <<<"${device}" | jq -r .device_id)" device-1
expect "the databases beside Keycloak's are there" \
    "$(kubectl -n "${NAMESPACE}" exec "$(kubectl -n "${NAMESPACE}" get pods -l cluster-name=acid-cluster,spilo-role=master -o name)" -c postgres -- \
        psql -U postgres -qAt -c "select count(*) from pg_database where datname in ('keycloakdb','ngb')")" 2

step "PASS"
