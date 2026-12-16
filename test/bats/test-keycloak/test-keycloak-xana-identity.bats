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
# The platform's identity for XANA's user management on a running platform
# (openspec gh-1414-keycloak-xana-user-management, contracts/platform-identity): the
# roles, realm_user without Tenant-Admin, and what the clients xana and
# xana-user-admin may and may not do in Keycloak and in the broker. The
# user-admin client makes exactly the role look-ups of XANA's user management
# (the user's available realm roles, and the admin console's ui-ext look-up of
# its available client roles), so that a Keycloak update that changes them fails
# here before XANA does. The default users, the tenant admin and xana-operator:
# test-keycloak-xana-operator.bats.

NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=http://keycloak.local/auth
NGSILD_URL=http://ngsild.local/ngsi-ld/v1
USER_SECRET=secret/credential-iff-realm-user-iff
ENTITY_ID=urn:xana-identity-test:entity-1
# a type without entities, so a test subscription never notifies its endpoint
SUBSCRIPTION_TYPE=https://industry-fusion.com/types/v0.9/XanaIdentitySubscriptionTest
TEST_USER_PREFIX=xana-identity-test-
TEST_PASSWORD=Xana-identity-test-1

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

secret_value() {  # secret_value <secret> <key>
    kubectl -n "${NAMESPACE}" get "secret/$1" -o jsonpath="{.data.$2}" | base64 -d
}

admin_token() {
    curl -sf -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=admin-cli \
        --data-urlencode "username=$(secret_value keycloak-initial-admin username)" \
        --data-urlencode "password=$(secret_value keycloak-initial-admin password)" \
        | jq -r .access_token
}

password_token() {  # password_token <username> <password>: a token of the broker's client
    curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=scorpio \
        --data-urlencode "username=$1" --data-urlencode "password=$2" \
        | jq -r .access_token
}

realm_user_token() {
    password_token realm_user "$(kubectl -n "${NAMESPACE}" get "${USER_SECRET}" -o jsonpath='{.data.password}' | base64 -d)"
}

client_token() {  # client_token <client>: the client-credentials token of a XANA client, from its Secret
    curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=client_credentials \
        --data-urlencode "client_id=$(secret_value "keycloak-client-secret-$1" CLIENT_ID)" \
        --data-urlencode "client_secret=$(secret_value "keycloak-client-secret-$1" CLIENT_SECRET)" \
        | jq -r .access_token
}

claims() {  # claims <token>: the token's payload as JSON
    local payload
    payload=$(cut -d. -f2 <<<"$1" | tr '_-' '/+')
    while [ $(( ${#payload} % 4 )) -ne 0 ]; do payload="${payload}="; done
    base64 -d <<<"${payload}" 2>/dev/null
}

admin_api() {  # admin_api <token> <method> <path> [body]: prints the HTTP status
    local args=(-s -o "${BATS_TEST_TMPDIR}/answer" -w '%{http_code}' -X "$2" -H "Authorization: Bearer $1")
    [ $# -lt 4 ] || args+=(-H "Content-Type: application/json" -d "$4")
    curl "${args[@]}" "${KEYCLOAK_URL}/admin/realms/${REALM}$3"
}

answer() {
    cat "${BATS_TEST_TMPDIR}/answer"
}

admin_api_user_id() {  # admin_api_user_id <username>: the user's id, read with the master admin
    curl -sf -H "Authorization: Bearer $(admin_token)" "${KEYCLOAK_URL}/admin/realms/${REALM}/users?username=$1&exact=true" | jq -r '.[0].id'
}

client_uuid() {  # client_uuid <admin token> <clientId>
    admin_api "$1" GET "/clients?clientId=$2" > /dev/null
    answer | jq -r '.[0].id'
}

entity_status() {  # entity_status <token>: HTTP status of reading the test entity
    curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $1" "${NGSILD_URL}/entities/${ENTITY_ID}"
}

subscription_status() {  # subscription_status <token> <subscription id>: HTTP status of creating it
    curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $1" \
        -H "Content-Type: application/ld+json" "${NGSILD_URL}/subscriptions" -d "{
            \"@context\": \"https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld\",
            \"id\": \"$2\",
            \"type\": \"Subscription\",
            \"entities\": [{\"type\": \"${SUBSCRIPTION_TYPE}\"}],
            \"notification\": {\"endpoint\": {\"uri\": \"http://localhost:9/xana-identity-test\", \"accept\": \"application/json\"}}}"
}

delete_subscription() {  # delete_subscription <token> <subscription id>: HTTP status of deleting it
    curl -s -o /dev/null -w '%{http_code}' -X DELETE -H "Authorization: Bearer $1" "${NGSILD_URL}/subscriptions/$2"
}

create_user() {  # create_user <admin-like token> <username>: prints the new user's id
    # the realm's user profile requires e-mail, first and last name, or sign-in is refused
    admin_api "$1" POST /users "{\"username\":\"$2\",\"enabled\":true,\"email\":\"$2@example.com\",\"firstName\":\"Test\",\"lastName\":\"$2\",\"credentials\":[{\"type\":\"password\",\"value\":\"${TEST_PASSWORD}\",\"temporary\":false}]}" > /dev/null
    admin_api "$1" GET "/users?username=$2&exact=true" > /dev/null
    answer | jq -r '.[0].id'
}

client_role() {  # client_role <token> <client uuid> <role>: the role's representation
    admin_api "$1" GET "/clients/$2/roles/$3" > /dev/null
    answer
}

# XANA's look-ups (XANA-AI-PDT, tenant-user-management), with only manage-users:
# a client role through the admin console's ui-ext look-up of the user's available
# client roles, a realm role through the user's available realm roles.
xana_client_role() {  # xana_client_role <token> <user id> <clientId> <role>: the look-up's entry
    [ "$(admin_api "$1" GET "/ui-ext/available-roles/users/$2?first=0&max=100&search=$4")" = 200 ] || return 1
    answer | jq -c --arg c "$3" --arg r "$4" '.[] | select(.client == $c and .role == $r)'
}

xana_grant_client_role() {  # xana_grant_client_role <token> <user id> <clientId> <role>: maps it as XANA does
    local entry
    entry=$(xana_client_role "$1" "$2" "$3" "$4")
    # the entry names the role's id and name, the client's client ID and the client's id
    [ "$(jq -c 'keys' <<<"${entry}")" = '["client","clientId","id","role"]' ] || return 1
    [ "$(admin_api "$1" POST "/users/$2/role-mappings/clients/$(jq -r .clientId <<<"${entry}")" \
        "$(jq -c '[{id, name: .role}]' <<<"${entry}")")" = 204 ]
}

xana_grant_realm_role() {  # xana_grant_realm_role <token> <user id> <role>: maps it as XANA does
    local role
    [ "$(admin_api "$1" GET "/users/$2/role-mappings/realm/available")" = 200 ] || return 1
    role=$(answer | jq -c --arg r "$3" '.[] | select(.name == $r)')
    [ -n "${role}" ] || return 1
    [ "$(admin_api "$1" POST "/users/$2/role-mappings/realm" "[${role}]")" = 204 ]
}

service_account_id() {  # service_account_id <token> <clientId>: the id of its service-account user
    admin_api "$1" GET "/users?username=service-account-$2&exact=true" > /dev/null
    answer | jq -r '.[0].id'
}

# ---------------------------------------------------------------------------
# Setup: one entity to read; teardown removes it and every test user.
# ---------------------------------------------------------------------------

setup_file() {
    local token
    token=$(realm_user_token)
    curl -s -o /dev/null -X DELETE -H "Authorization: Bearer ${token}" "${NGSILD_URL}/entities/${ENTITY_ID}"
    curl -sf -o /dev/null -X POST -H "Authorization: Bearer ${token}" -H "Content-Type: application/ld+json" \
        "${NGSILD_URL}/entities/" -d "{
            \"@context\": \"https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld\",
            \"id\": \"${ENTITY_ID}\",
            \"type\": \"https://industry-fusion.com/types/v0.9/XanaIdentityTest\",
            \"https://industry-fusion.com/types/v0.9/value\": {\"type\": \"Property\", \"value\": 1}}"
}

teardown_file() {
    local token id sa scorpio
    token=$(admin_token)
    # a self-granted Factory-Admin that a failed test left on xana-user-admin's service account
    sa=$(curl -sf -H "Authorization: Bearer ${token}" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users?username=service-account-xana-user-admin&exact=true" | jq -r '.[0].id')
    scorpio=$(curl -sf -H "Authorization: Bearer ${token}" "${KEYCLOAK_URL}/admin/realms/${REALM}/clients?clientId=scorpio" | jq -r '.[0].id')
    curl -s -o /dev/null -X DELETE -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${sa}/role-mappings/clients/${scorpio}" \
        -d "[$(curl -sf -H "Authorization: Bearer ${token}" "${KEYCLOAK_URL}/admin/realms/${REALM}/clients/${scorpio}/roles/Factory-Admin")]"
    for id in $(curl -sf -H "Authorization: Bearer ${token}" \
            "${KEYCLOAK_URL}/admin/realms/${REALM}/users?search=${TEST_USER_PREFIX}&max=100" | jq -r '.[].id'); do
        curl -s -o /dev/null -X DELETE -H "Authorization: Bearer ${token}" "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${id}"
    done
    token=$(realm_user_token)
    curl -s -o /dev/null -X DELETE -H "Authorization: Bearer ${token}" "${NGSILD_URL}/entities/${ENTITY_ID}"
    for id in urn:xana-identity-test:subscription-xana urn:xana-identity-test:subscription-reader; do
        curl -s -o /dev/null -X DELETE -H "Authorization: Bearer ${token}" "${NGSILD_URL}/subscriptions/${id}"
    done
}

# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------

@test "the realm has the realm roles kms-admin and Tenant-Admin" {
    token=$(admin_token)
    for role in kms-admin Tenant-Admin; do
        [ "$(admin_api "${token}" GET "/roles/${role}")" = 200 ]
    done
}

@test "scorpio and fuseki have Factory-Admin and Factory-Reader" {
    token=$(admin_token)
    for c in scorpio fuseki; do
        uuid=$(client_uuid "${token}" "${c}")
        for role in Factory-Admin Factory-Reader; do
            [ "$(admin_api "${token}" GET "/clients/${uuid}/roles/${role}")" = 200 ]
        done
    done
}

@test "scorpio has the client role Subscriber" {
    token=$(admin_token)
    uuid=$(client_uuid "${token}" scorpio)
    [ "$(admin_api "${token}" GET "/clients/${uuid}/roles/Subscriber")" = 200 ]
}

@test "a user who holds only Factory-Reader may not subscribe" {
    token=$(admin_token)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}reader-only")
    scorpio=$(client_uuid "${token}" scorpio)
    role=$(client_role "${token}" "${scorpio}" Factory-Reader)
    [ "$(admin_api "${token}" POST "/users/${id}/role-mappings/clients/${scorpio}" "[${role}]")" = 204 ]
    user_token=$(password_token "${TEST_USER_PREFIX}reader-only" "${TEST_PASSWORD}")
    [ "$(subscription_status "${user_token}" urn:xana-identity-test:subscription-reader)" = 403 ]
}

@test "realm_user's token carries its Factory-Admin" {
    c=$(claims "$(realm_user_token)")
    jq -e '.resource_access.scorpio.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
}

@test "a new realm gives realm_user no Tenant-Admin" {
    # What a new realm gets is the realm import, whatever this realm's history; tenant-admin is the
    # first superuser (test-keycloak-xana-operator.bats). That the Job doesn't add the role to an
    # existing realm is checked before and after a run in test-keycloak-xana-identity-upgrade.bats.
    import=$(kubectl -n "${NAMESPACE}" get keycloakrealmimport/iff-keycloak-realm-import -o json)
    jq -e '.spec.realm.users[] | select(.username == "realm_user")' <<<"${import}" > /dev/null
    run jq -e '.spec.realm.users[] | select(.username == "realm_user") | (.realmRoles // []) | index("Tenant-Admin")' <<<"${import}"
    [ "${status}" -ne 0 ]
}

@test "a user who holds only Tenant-Admin reads no data" {
    token=$(admin_token)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}tenant-only")
    admin_api "${token}" GET /roles/Tenant-Admin > /dev/null
    [ "$(admin_api "${token}" POST "/users/${id}/role-mappings/realm" "[$(answer)]")" = 204 ]
    user_token=$(password_token "${TEST_USER_PREFIX}tenant-only" "${TEST_PASSWORD}")
    jq -e '.realm_access.roles | index("Tenant-Admin")' <<<"$(claims "${user_token}")" > /dev/null
    status=$(entity_status "${user_token}")
    [ "${status}" = 401 ] || [ "${status}" = 403 ]
}

# ---------------------------------------------------------------------------
# The xana client
# ---------------------------------------------------------------------------

@test "both XANA Secrets give working client credentials" {
    for c in xana xana-user-admin; do
        token=$(client_token "${c}")
        [ "$(jq -r .azp <<<"$(claims "${token}")")" = "${c}" ]
    done
}

@test "the xana token carries Factory-Reader and Subscriber, not Factory-Admin" {
    roles=$(jq -c '.resource_access.scorpio.roles' <<<"$(claims "$(client_token xana)")")
    jq -e 'index("Factory-Reader") and index("Subscriber")' <<<"${roles}" > /dev/null
    run jq -e 'index("Factory-Admin")' <<<"${roles}"
    [ "${status}" -ne 0 ]
}

@test "the xana token is for the MQTT broker" {
    jq -e '.aud | if type == "array" then . else [.] end | index("mqtt-broker")' \
        <<<"$(claims "$(client_token xana)")" > /dev/null
}

@test "the xana client reads an entity" {
    [ "$(entity_status "$(client_token xana)")" = 200 ]
}

@test "the xana client cannot change data" {
    status=$(curl -s -o /dev/null -w '%{http_code}' -X PATCH -H "Authorization: Bearer $(client_token xana)" \
        -H "Content-Type: application/ld+json" "${NGSILD_URL}/entities/${ENTITY_ID}/attrs" -d '{
            "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
            "https://industry-fusion.com/types/v0.9/value": {"type": "Property", "value": 2}}')
    [ "${status}" = 403 ]
}

@test "the xana client creates and deletes a subscription" {
    token=$(client_token xana)
    [ "$(subscription_status "${token}" urn:xana-identity-test:subscription-xana)" = 201 ]
    [ "$(delete_subscription "${token}" urn:xana-identity-test:subscription-xana)" = 204 ]
}

@test "the xana client cannot sign in users" {
    password=$(kubectl -n "${NAMESPACE}" get "${USER_SECRET}" -o jsonpath='{.data.password}' | base64 -d)
    run curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=xana \
        --data-urlencode "client_secret=$(secret_value keycloak-client-secret-xana CLIENT_SECRET)" \
        --data-urlencode username=realm_user --data-urlencode "password=${password}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    [ "$(jq -r .error <<<"${output}")" = unauthorized_client ]
}

# ---------------------------------------------------------------------------
# The xana-user-admin client
# ---------------------------------------------------------------------------

@test "the user-admin client finds Factory-Reader on scorpio and fuseki and kms-admin as XANA does, and the user's token carries them" {
    token=$(client_token xana-user-admin)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}reader")
    [ -n "${id}" ] && [ "${id}" != null ]
    xana_grant_client_role "${token}" "${id}" scorpio Factory-Reader
    xana_grant_client_role "${token}" "${id}" fuseki Factory-Reader
    xana_grant_realm_role "${token}" "${id}" kms-admin
    c=$(claims "$(password_token "${TEST_USER_PREFIX}reader" "${TEST_PASSWORD}")")
    jq -e '.resource_access.scorpio.roles | index("Factory-Reader")' <<<"${c}" > /dev/null
    jq -e '.resource_access.fuseki.roles | index("Factory-Reader")' <<<"${c}" > /dev/null
    jq -e '.realm_access.roles | index("kms-admin")' <<<"${c}" > /dev/null
    [ "$(entity_status "$(password_token "${TEST_USER_PREFIX}reader" "${TEST_PASSWORD}")")" = 200 ]
}

@test "the user-admin client gives Factory-Admin on scorpio and fuseki as XANA does" {
    token=$(client_token xana-user-admin)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}admin")
    xana_grant_client_role "${token}" "${id}" scorpio Factory-Admin
    xana_grant_client_role "${token}" "${id}" fuseki Factory-Admin
    c=$(claims "$(password_token "${TEST_USER_PREFIX}admin" "${TEST_PASSWORD}")")
    jq -e '.resource_access.scorpio.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
    jq -e '.resource_access.fuseki.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
    # a role the user holds is no longer offered
    [ -z "$(xana_client_role "${token}" "${id}" scorpio Factory-Admin)" ]
}

@test "the user-admin client manages a user's lifecycle" {
    token=$(client_token xana-user-admin)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}lifecycle")
    xana_grant_client_role "${token}" "${id}" scorpio Factory-Reader
    [ "$(admin_api "${token}" PUT "/users/${id}/reset-password" '{"type":"password","value":"Xana-identity-temp-2","temporary":true}')" = 204 ]
    admin_api "${token}" GET "/users/${id}" > /dev/null
    [ "$(admin_api "${token}" PUT "/users/${id}" "$(answer | jq -c '.enabled = false')")" = 204 ]
    admin_api "${token}" GET "/users/${id}" > /dev/null
    [ "$(answer | jq -r .enabled)" = false ]
    [ "$(admin_api "${token}" PUT "/users/${id}" "$(answer | jq -c '.enabled = true')")" = 204 ]
    [ "$(admin_api "${token}" POST "/users/${id}/logout")" = 204 ]
    # a role is removed with the ids of the user's own role mappings
    admin_api "${token}" GET "/users/${id}/role-mappings" > /dev/null
    scorpio=$(answer | jq -r '.clientMappings.scorpio.id')
    role=$(answer | jq -c '[.clientMappings.scorpio.mappings[] | select(.name == "Factory-Reader")]')
    [ "$(admin_api "${token}" DELETE "/users/${id}/role-mappings/clients/${scorpio}" "${role}")" = 204 ]
    [ "$(admin_api "${token}" DELETE "/users/${id}")" = 204 ]
}

@test "the user-admin client cannot read any client's secret" {
    admin=$(admin_token)
    token=$(client_token xana-user-admin)
    for c in xana "$(secret_value keycloak-client-secret-xana-operator CLIENT_ID)" scorpio xana-user-admin; do
        uuid=$(client_uuid "${admin}" "${c}")
        [ -n "${uuid}" ] && [ "${uuid}" != null ]
        [ "$(admin_api "${token}" GET "/clients/${uuid}/client-secret")" = 403 ]
        [ "$(admin_api "${token}" GET "/clients/${uuid}")" = 403 ]
        [ "$(admin_api "${token}" POST "/clients/${uuid}/client-secret")" = 403 ]
    done
    # the search by client ID answers no client: refused, or an empty list
    status=$(admin_api "${token}" GET "/clients?clientId=xana")
    [ "${status}" = 403 ] || { [ "${status}" = 200 ] && [ "$(answer | jq length)" = 0 ]; }
    run grep -qF "$(secret_value keycloak-client-secret-xana CLIENT_SECRET)" "${BATS_TEST_TMPDIR}/answer"
    [ "${status}" -ne 0 ]
}

@test "the user-admin client cannot grant admin roles it does not hold" {
    admin=$(admin_token)
    id=$(create_user "${admin}" "${TEST_USER_PREFIX}escalation")
    rm=$(client_uuid "${admin}" realm-management)
    token=$(client_token xana-user-admin)
    for name in realm-admin manage-realm manage-clients view-clients view-realm impersonation; do
        role=$(client_role "${admin}" "${rm}" "${name}")
        status=$(admin_api "${token}" POST "/users/${id}/role-mappings/clients/${rm}" "[${role}]")
        [ "${status}" = 403 ]
    done
    admin_api "${admin}" GET "/users/${id}/role-mappings/clients/${rm}" > /dev/null
    [ "$(answer | jq length)" = 0 ]
}

@test "the user-admin client cannot impersonate" {
    admin=$(admin_token)
    id=$(create_user "${admin}" "${TEST_USER_PREFIX}impersonated")
    [ "$(admin_api "$(client_token xana-user-admin)" POST "/users/${id}/impersonation")" = 403 ]
}

@test "the user-admin client cannot change the realm" {
    token=$(client_token xana-user-admin)
    [ "$(admin_api "${token}" POST /clients '{"clientId":"xana-identity-test-client"}')" = 403 ]
    [ "$(admin_api "${token}" POST /roles '{"name":"xana-identity-test-role"}')" = 403 ]
}

@test "the user-admin client reads no data" {
    status=$(entity_status "$(client_token xana-user-admin)")
    [ "${status}" = 401 ] || [ "${status}" = 403 ]
}

@test "Keycloak lets the user-admin client give itself a data role, which the next upgrade removes" {
    # what the upgrade Job repairs (test-keycloak-xana-identity-upgrade.bats); undone here at once
    token=$(client_token xana-user-admin)
    sa=$(service_account_id "${token}" xana-user-admin)
    [ -n "${sa}" ] && [ "${sa}" != null ]
    xana_grant_client_role "${token}" "${sa}" scorpio Factory-Admin
    jq -e '.resource_access.scorpio.roles | index("Factory-Admin")' <<<"$(claims "$(client_token xana-user-admin)")" > /dev/null
    admin=$(admin_token)
    scorpio=$(client_uuid "${admin}" scorpio)
    [ "$(admin_api "${admin}" DELETE "/users/${sa}/role-mappings/clients/${scorpio}" "[$(client_role "${admin}" "${scorpio}" Factory-Admin)]")" = 204 ]
    run jq -e '.resource_access.scorpio.roles // [] | index("Factory-Admin")' <<<"$(claims "$(client_token xana-user-admin)")"
    [ "${status}" -ne 0 ]
}

@test "the user-admin client cannot set a password on a service account" {
    token=$(client_token xana-user-admin)
    sa=$(service_account_id "${token}" xana)
    [ -n "${sa}" ] && [ "${sa}" != null ]
    [ "$(admin_api "${token}" PUT "/users/${sa}/reset-password" '{"type":"password","value":"Xana-identity-sa-3","temporary":false}')" = 400 ]
    admin_api "$(admin_token)" GET "/users/${sa}/credentials" > /dev/null
    [ "$(answer | jq '[.[] | select(.type == "password")] | length')" = 0 ]
}

@test "the user-admin client stores no undeclared user attribute such as IF_COMPANY" {
    token=$(client_token xana-user-admin)
    id=$(create_user "${token}" "${TEST_USER_PREFIX}attribute")
    admin_api "${token}" GET "/users/${id}" > /dev/null
    status=$(admin_api "${token}" PUT "/users/${id}" "$(answer | jq -c '.attributes = {"IF_COMPANY": ["urn:xana-identity-test:company"]}')")
    [ "${status}" = 204 ] || [ "${status}" = 400 ]
    admin_api "$(admin_token)" GET "/users/${id}" > /dev/null
    [ "$(answer | jq -c '.attributes.IF_COMPANY // "none"')" = '"none"' ]
}

@test "a password sign-in's access token names the user by id, through scorpio and through device" {
    id=$(admin_api_user_id realm_user)
    [ -n "${id}" ]
    for c in scorpio device; do
        token=$(curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
            --data-urlencode grant_type=password --data-urlencode "client_id=${c}" --data-urlencode username=realm_user \
            --data-urlencode "password=$(secret_value credential-iff-realm-user-iff password)" | jq -r .access_token)
        [ "$(jq -r '.sub // empty' <<<"$(claims "${token}")")" = "${id}" ]
    done
}

@test "a browser sign-in through alerta-ui would name the user by id" {
    # Keycloak's own preview of the token a user gets from the client
    token=$(admin_token)
    id=$(admin_api_user_id realm_user)
    curl -sf -H "Authorization: Bearer ${token}" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/clients/$(client_uuid "${token}" alerta-ui)/evaluate-scopes/generate-example-access-token?scope=openid&userId=${id}" \
        | jq -e --arg id "${id}" '.sub == $id'
}

@test "a token that is not for the admin API is refused there" {
    # realm_user holds manage-users, but scorpio's tokens are for data
    token=$(curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=scorpio --data-urlencode username=realm_user \
        --data-urlencode "password=$(secret_value credential-iff-realm-user-iff password)" | jq -r .access_token)
    [ "$(admin_api "${token}" GET /users)" = 401 ]
}

@test "the issuer follows the ingress' scheme, and no forged host gets into it" {
    issuer() {  # issuer <header>...: the issuer Keycloak names, asked past the ingress, which sets the headers itself
        local args=()
        for h in "$@"; do args+=(-H "${h}"); done
        kubectl -n "${NAMESPACE}" run "issuer-${RANDOM}" --rm -i --restart=Never --quiet --image=curlimages/curl:8.11.1 -- \
            -s "${args[@]}" "http://keycloak-service:8080/auth/realms/${REALM}/.well-known/openid-configuration" | jq -r .issuer
    }
    [ "$(issuer 'Host: keycloak.local' 'X-Forwarded-Proto: http' 'X-Forwarded-Port: 80')" = "http://keycloak.local/auth/realms/${REALM}" ]
    [ "$(issuer 'Host: keycloak.local' 'X-Forwarded-Proto: https' 'X-Forwarded-Port: 443')" = "https://keycloak.local/auth/realms/${REALM}" ]
    [ "$(issuer 'Host: keycloak.local' 'X-Forwarded-Proto: https' 'X-Forwarded-Port: 443' 'X-Forwarded-Host: evil.example')" = "https://keycloak.local/auth/realms/${REALM}" ]
}
