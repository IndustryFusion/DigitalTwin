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
# Lists the offline sessions of realm iff that the limits of
# keycloak.realmSecurity.offlineSessions end, of every client: devices and tools.
#
#   list-offline-sessions.sh [days for device] [days for other clients]
#
# The defaults are the chart's, 365 and 30. One line per session: client, user, IP
# address, sign-in and last use. It only reads. The admin's name and password come
# from ADMIN_USER and ADMIN_PASSWORD, or else from the Secret keycloak-initial-admin;
# KEYCLOAK_URL names another Keycloak than the local platform's.

set -euo pipefail

KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth}
NAMESPACE=${NAMESPACE:-iff}
REALM=${REALM:-iff}
DEVICE_DAYS=${1:-365}
OTHER_DAYS=${2:-30}
PAGE=${PAGE:-500}

for days in "${DEVICE_DAYS}" "${OTHER_DAYS}"; do
    if ! [[ "${days}" =~ ^[0-9]+$ ]]; then
        echo "Usage: $(basename "$0") [days for device] [days for other clients]" >&2
        exit 2
    fi
done

admin_secret() {  # admin_secret <key>
    kubectl -n "${NAMESPACE}" get secret/keycloak-initial-admin -o jsonpath="{.data.$1}" | base64 -d
}
ADMIN_USER=${ADMIN_USER:-$(admin_secret username)}
ADMIN_PASSWORD=${ADMIN_PASSWORD:-$(admin_secret password)}

api() {  # api <path>: with a new token each time, since the admin's lives for a minute only
    local token
    # the password on stdin, not as an argument
    token=$(printf '%s' "${ADMIN_PASSWORD}" | curl -sSf --data-urlencode grant_type=password \
        --data-urlencode client_id=admin-cli --data-urlencode "username=${ADMIN_USER}" \
        --data-urlencode password@- "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" | jq -r .access_token)
    curl -sSf -H @- "${KEYCLOAK_URL}/admin/realms/${REALM}$1" <<<"Authorization: Bearer ${token}"
}

found=0
clients=$(api /clients | jq -r '.[] | [.id, .clientId] | @tsv')
while IFS=$'\t' read -r id client; do
    days=${OTHER_DAYS}
    [ "${client}" != device ] || days=${DEVICE_DAYS}
    before=$(( ($(date +%s) - days * 86400) * 1000 ))
    first=0
    while :; do
        page=$(api "/clients/${id}/offline-sessions?first=${first}&max=${PAGE}")
        lines=$(jq -r --arg client "${client}" --argjson before "${before}" '.[] | select(.start <= $before)
            | "\($client)\t\(.username)\t\(.ipAddress)\tsigned in \(.start / 1000 | floor | todate)\tlast used \(.lastAccess / 1000 | floor | todate)"' <<<"${page}")
        if [ -n "${lines}" ]; then
            echo "${lines}"
            found=$((found + $(wc -l <<<"${lines}")))
        fi
        [ "$(jq length <<<"${page}")" -eq "${PAGE}" ] || break
        first=$((first + PAGE))
    done
done <<<"${clients}"
echo "${found} offline sessions are older than ${DEVICE_DAYS} days (device) or ${OTHER_DAYS} days (other clients)" >&2
