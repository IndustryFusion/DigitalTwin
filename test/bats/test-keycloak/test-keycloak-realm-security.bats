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
# The security settings of the realm iff on a running platform (openspec
# gh-1414-keycloak-xana-user-management, helm/keycloak-realm-security): events,
# session limits and brute-force protection. Every test works on users and a
# client of its own, named with TEST_PREFIX, never on realm_user, and removes
# them afterwards; the realm's settings are only read, so the short idle
# timeout of the session test is a client attribute of the test's own client.
# Administration events carry their details: the tests check that a role grant
# names the role and that no password or client secret reaches an event.

NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=http://keycloak.local/auth
TEST_PREFIX=realm-security-test-
TEST_PASSWORD=Realm-security-test-1
WRONG_PASSWORD=Realm-security-wrong-1
IDLE_CLIENT=${TEST_PREFIX}idle
SECRET_CLIENT=${TEST_PREFIX}secret
IDLE_SECONDS=5
OFFLINE_SECONDS=20
UNKNOWN_USER=${TEST_PREFIX}no-such-person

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

api() {  # api <method> <path> [body]: prints the HTTP status, the answer is in answer
    local args=(-s -o "${BATS_TEST_TMPDIR}/answer" -w '%{http_code}' -X "$1" -H "Authorization: Bearer ${TOKEN}")
    [ $# -lt 3 ] || args+=(-H "Content-Type: application/json" -d "$3")
    curl "${args[@]}" "${KEYCLOAK_URL}/admin/realms/${REALM}$2"
}

answer() {
    cat "${BATS_TEST_TMPDIR}/answer"
}

sign_in() {  # sign_in <client> <username> <password>: the token endpoint's answer to a password grant
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode "client_id=$1" \
        --data-urlencode "username=$2" --data-urlencode "password=$3"
}

refresh() {  # refresh <client> <refresh token>: the token endpoint's answer to a refresh grant
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=refresh_token --data-urlencode "client_id=$1" \
        --data-urlencode "refresh_token=$2"
}

claims() {  # claims <token>: the token's payload as JSON
    local payload
    payload=$(cut -d. -f2 <<<"$1" | tr '_-' '/+')
    while [ $(( ${#payload} % 4 )) -ne 0 ]; do payload="${payload}="; done
    base64 -d <<<"${payload}" 2>/dev/null
}

create_user() {  # create_user <name>: prints the new user's id
    local name="${TEST_PREFIX}$1"
    # the realm's user profile requires e-mail, first and last name, or sign-in is refused
    api POST /users "{\"username\":\"${name}\",\"enabled\":true,\"email\":\"${name}@example.com\",\"firstName\":\"Test\",\"lastName\":\"${name}\",\"credentials\":[{\"type\":\"password\",\"value\":\"${TEST_PASSWORD}\",\"temporary\":false}]}" > /dev/null
    api GET "/users?username=${name}&exact=true" > /dev/null
    answer | jq -r '.[0].id'
}

until_found() {  # until_found <path> <jq filter>: waits up to 20 s until the filter on the answer holds
    for _ in $(seq 1 20); do
        api GET "$1" > /dev/null
        if answer | jq -e "$2" > /dev/null; then return 0; fi
        sleep 1
    done
    return 1
}

remove_test_objects() {  # every test user, with its brute-force state, and the test client
    local id
    api GET "/users?search=${TEST_PREFIX}&max=100" > /dev/null
    for id in $(answer | jq -r '.[].id'); do
        api DELETE "/attack-detection/brute-force/users/${id}" > /dev/null
        api DELETE "/users/${id}" > /dev/null
    done
    for c in "${IDLE_CLIENT}" "${SECRET_CLIENT}"; do
        api GET "/clients?clientId=${c}" > /dev/null
        for id in $(answer | jq -r '.[].id'); do
            api DELETE "/clients/${id}" > /dev/null
        done
    done
}

client_token() {  # client_token <client>: the client-credentials token of a XANA client, from its Secret
    curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=client_credentials \
        --data-urlencode "client_id=$(secret_value "keycloak-client-secret-$1" CLIENT_ID)" \
        --data-urlencode "client_secret=$(secret_value "keycloak-client-secret-$1" CLIENT_SECRET)" \
        | jq -r .access_token
}

admin_events_of() {  # admin_events_of <resource path>: waits for its admin events, which are then the answer
    until_found "/admin-events?max=500" "map(select(.resourcePath == \"$1\")) | length > 0"
    answer | jq -c --arg p "$1" 'map(select(.resourcePath == $p))' > "${BATS_TEST_TMPDIR}/events"
    cp "${BATS_TEST_TMPDIR}/events" "${BATS_TEST_TMPDIR}/answer"
}

setup_file() {
    BATS_TEST_TMPDIR="${BATS_FILE_TMPDIR}" TOKEN=$(admin_token) remove_test_objects
}

teardown_file() {
    BATS_TEST_TMPDIR="${BATS_FILE_TMPDIR}" TOKEN=$(admin_token) remove_test_objects
}

setup() {
    TOKEN=$(admin_token)
}

teardown() {
    remove_test_objects
}

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@test "the realm has the configured session and brute-force settings" {
    [ "$(api GET "")" = 200 ]
    [ "$(answer | jq -c '[.ssoSessionIdleTimeout, .ssoSessionMaxLifespan, .rememberMe, .offlineSessionIdleTimeout, .offlineSessionMaxLifespanEnabled, .offlineSessionMaxLifespan]')" \
        = '[28800,86400,false,2592000,true,31536000]' ]
    [ "$(answer | jq -c '[.bruteForceProtected, .permanentLockout, .maxTemporaryLockouts, .failureFactor, .waitIncrementSeconds, .maxFailureWaitSeconds, .maxDeltaTimeSeconds]')" \
        = '[true,false,0,10,60,900,43200]' ]
}

@test "the realm records events for 30 days, and admin events with their details for 30 days" {
    [ "$(api GET "")" = 200 ]
    [ "$(answer | jq -r .attributes.adminEventsExpiration)" = 2592000 ]
    [ "$(api GET /events/config)" = 200 ]
    [ "$(answer | jq -c '[.eventsEnabled, .eventsExpiration, .adminEventsEnabled, .adminEventsDetailsEnabled]')" \
        = '[true,2592000,true,true]' ]
    answer | jq -e '.enabledEventTypes | index("LOGIN_ERROR") and index("UPDATE_PASSWORD")' > /dev/null
    answer | jq -e '.eventsListeners | index("jboss-logging")' > /dev/null
}

# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

@test "a failed sign-in is a LOGIN_ERROR event of that user" {
    id=$(create_user login-error)
    [ -n "${id}" ] && [ "${id}" != null ]
    run sign_in scorpio "${TEST_PREFIX}login-error" "${WRONG_PASSWORD}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    until_found "/events?type=LOGIN_ERROR&user=${id}" 'length > 0 and all(.type == "LOGIN_ERROR")'
}

@test "a failed sign-in of an unknown username is a LOGIN_ERROR with that username and the caller's address" {
    run sign_in scorpio "${UNKNOWN_USER}" "${WRONG_PASSWORD}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    until_found "/events?type=LOGIN_ERROR&max=200" \
        "map(select(.details.username == \"${UNKNOWN_USER}\")) | length > 0"
    e=$(answer | jq -c --arg u "${UNKNOWN_USER}" 'map(select(.details.username == $u)) | .[0]')
    [ "$(jq -r .error <<<"${e}")" = user_not_found ]
    [ -n "$(jq -r '.ipAddress // empty' <<<"${e}")" ]
    run grep -qF "${WRONG_PASSWORD}" <<<"$(answer)"
    [ "${status}" -ne 0 ]
}

@test "no password is in an administration event: a user created with one, a PUT with one, a reset" {
    created=Realm-security-created-2
    put=Realm-security-put-3
    reset=Realm-security-reset-4
    name="${TEST_PREFIX}admin-event"
    [ "$(api POST /users "{\"username\":\"${name}\",\"enabled\":true,\"email\":\"${name}@example.com\",\"firstName\":\"Test\",\"lastName\":\"${name}\",\"credentials\":[{\"type\":\"password\",\"value\":\"${created}\",\"temporary\":true}]}")" = 201 ]
    api GET "/users?username=${name}&exact=true" > /dev/null
    id=$(answer | jq -r '.[0].id')
    api GET "/users/${id}" > /dev/null
    [ "$(api PUT "/users/${id}" "$(answer | jq -c --arg p "${put}" '.credentials = [{type: "password", value: $p, temporary: false}]')")" = 204 ]
    [ "$(api PUT "/users/${id}/reset-password" "{\"type\":\"password\",\"value\":\"${reset}\",\"temporary\":false}")" = 204 ]
    admin_events_of "users/${id}"
    # the create and the PUT, with the user's representation but no credentials
    jq -e 'map(.operationType) | index("CREATE") and index("UPDATE")' "${BATS_TEST_TMPDIR}/events" > /dev/null
    jq -e 'map(select(.representation)) | length >= 2' "${BATS_TEST_TMPDIR}/events" > /dev/null
    admin_events_of "users/${id}/reset-password"
    api GET "/admin-events?max=500" > /dev/null
    run grep -qE "${created}|${put}|${reset}" "${BATS_TEST_TMPDIR}/answer"
    [ "${status}" -ne 0 ]
}

@test "setting a client's secret as the README rotates one stores no secret in the event" {
    chosen=Realm-security-chosen-secret-5
    [ "$(api POST /clients "{\"clientId\":\"${SECRET_CLIENT}\",\"publicClient\":false,\"serviceAccountsEnabled\":true,\"standardFlowEnabled\":false}")" = 201 ]
    api GET "/clients?clientId=${SECRET_CLIENT}" > /dev/null
    id=$(answer | jq -r '.[0].id')
    # helm/README.md: the client's representation with the chosen secret, sent to the client
    [ "$(api PUT "/clients/${id}" "{\"secret\":\"${chosen}\"}")" = 204 ]
    api GET "/clients/${id}/client-secret" > /dev/null
    [ "$(answer | jq -r .value)" = "${chosen}" ]
    admin_events_of "clients/${id}"
    jq -e 'map(.operationType) | index("UPDATE")' "${BATS_TEST_TMPDIR}/events" > /dev/null
    run grep -qF "${chosen}" "${BATS_TEST_TMPDIR}/events"
    [ "${status}" -ne 0 ]
}

@test "a role grant by xana-user-admin is an admin event that names the role and the client" {
    id=$(create_user granted)
    token=$(client_token xana-user-admin)
    curl -sf -o "${BATS_TEST_TMPDIR}/entries" -H "Authorization: Bearer ${token}" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/ui-ext/available-roles/users/${id}?first=0&max=100&search=Factory-Reader"
    entry=$(jq -c '.[] | select(.client == "scorpio" and .role == "Factory-Reader")' "${BATS_TEST_TMPDIR}/entries")
    scorpio=$(jq -r .clientId <<<"${entry}")
    curl -sf -X POST -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${id}/role-mappings/clients/${scorpio}" \
        -d "$(jq -c '[{id, name: .role}]' <<<"${entry}")"
    admin_events_of "users/${id}/role-mappings/clients/${scorpio}"
    api GET "/clients?clientId=$(secret_value keycloak-client-secret-xana-user-admin CLIENT_ID)" > /dev/null
    uadmin=$(answer | jq -r '.[0].id')
    e=$(jq -c 'map(select(.operationType == "CREATE")) | .[0]' "${BATS_TEST_TMPDIR}/events")
    [ "$(jq -r .authDetails.clientId <<<"${e}")" = "${uadmin}" ]
    jq -r .representation <<<"${e}" | jq -e 'map(.name) | index("Factory-Reader")' > /dev/null
}

@test "xana-user-admin reads no events" {
    token=$(client_token xana-user-admin)
    for path in events admin-events; do
        [ "$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${token}" "${KEYCLOAK_URL}/admin/realms/${REALM}/${path}")" = 403 ]
    done
}

# ---------------------------------------------------------------------------
# Brute-force protection
# ---------------------------------------------------------------------------

@test "too many wrong passwords lock the user for a while, and an administrator unlocks it" {
    id=$(create_user lockout)
    user="${TEST_PREFIX}lockout"
    api GET "" > /dev/null
    failures=$(answer | jq -r .failureFactor)
    [ "${failures}" -gt 0 ]
    for _ in $(seq 1 "${failures}"); do
        sign_in scorpio "${user}" "${WRONG_PASSWORD}" > /dev/null
        # slower than the quick-login check, so the failure factor is what locks the user
        sleep 1.2
    done
    # now even the right password is refused
    run sign_in scorpio "${user}" "${TEST_PASSWORD}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    [ "$(api GET "/attack-detection/brute-force/users/${id}")" = 200 ]
    answer | jq -e '.disabled == true' > /dev/null
    # unlocking ends the lockout at once
    [ "$(api DELETE "/attack-detection/brute-force/users/${id}")" = 204 ]
    run sign_in scorpio "${user}" "${TEST_PASSWORD}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" != none ]
}

# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

@test "a session idle longer than its timeout cannot be refreshed" {
    # a client of the test's own with a short idle timeout, so the realm's limits stay as they are;
    # without offline_access among its scopes, so its refresh token is not an offline token
    [ "$(api POST /clients "{\"clientId\":\"${IDLE_CLIENT}\",\"publicClient\":true,\"standardFlowEnabled\":false,\"directAccessGrantsEnabled\":true,\"defaultClientScopes\":[],\"optionalClientScopes\":[],\"attributes\":{\"client.session.idle.timeout\":\"${IDLE_SECONDS}\"}}")" = 201 ]
    create_user idle > /dev/null
    run sign_in "${IDLE_CLIENT}" "${TEST_PREFIX}idle" "${TEST_PASSWORD}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ -n "${rt}" ]
    c=$(claims "${rt}")
    [ "$(jq -r .typ <<<"${c}")" = Refresh ]
    [ "$(jq -r '.exp - .iat' <<<"${c}")" -le "${IDLE_SECONDS}" ]
    # within the idle time a refresh works
    run refresh "${IDLE_CLIENT}" "${rt}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ -n "${rt}" ]
    sleep $(( IDLE_SECONDS + 3 ))
    run refresh "${IDLE_CLIENT}" "${rt}"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    [ "$(jq -r .error <<<"${output}")" = invalid_grant ]
}

@test "a device's refresh token is an offline token, which the session limits do not end" {
    create_user device > /dev/null
    # the password grant of the device onboarding (NgsildAgent util/get-onboarding-token.sh)
    run sign_in device "${TEST_PREFIX}device" "${TEST_PASSWORD}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ -n "${rt}" ]
    [ "$(jq -r .typ <<<"$(claims "${rt}")")" = Offline ]
    # it has an end, and the client no shorter maximum than the realm's 365 days
    [ "$(jq -r .refresh_expires_in <<<"${output}")" -gt 0 ]
    [ "$(api GET "/clients?clientId=device")" = 200 ]
    [ "$(answer | jq -r '.[0].attributes["client.offline.session.max.lifespan"] // "none"')" = none ]
}

@test "a scorpio password grant's refresh token is an offline token too, which ends after 30 days at most" {
    create_user scorpio > /dev/null
    run sign_in scorpio "${TEST_PREFIX}scorpio" "${TEST_PASSWORD}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ -n "${rt}" ]
    [ "$(jq -r .typ <<<"$(claims "${rt}")")" = Offline ]
    [ "$(jq -r .refresh_expires_in <<<"${output}")" -gt 0 ]
    [ "$(jq -r .refresh_expires_in <<<"${output}")" -le 2592000 ]
}

@test "an offline token ends with its client's maximum, however often it was refreshed" {
    [ "$(api POST /clients "{\"clientId\":\"${IDLE_CLIENT}\",\"publicClient\":true,\"standardFlowEnabled\":false,\"directAccessGrantsEnabled\":true,\"defaultClientScopes\":[\"offline_access\"],\"optionalClientScopes\":[],\"attributes\":{\"client.offline.session.max.lifespan\":\"${OFFLINE_SECONDS}\"}}")" = 201 ]
    create_user offline > /dev/null
    run sign_in "${IDLE_CLIENT}" "${TEST_PREFIX}offline" "${TEST_PASSWORD}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ "$(jq -r .typ <<<"$(claims "${rt}")")" = Offline ]
    sleep $(( OFFLINE_SECONDS / 2 ))
    # within the maximum a refresh works, and does not extend it
    run refresh "${IDLE_CLIENT}" "${rt}"
    rt=$(jq -r '.refresh_token // empty' <<<"${output}")
    [ -n "${rt}" ]
    [ "$(jq -r .refresh_expires_in <<<"${output}")" -le $(( OFFLINE_SECONDS / 2 )) ]
    sleep $(( OFFLINE_SECONDS / 2 + 3 ))
    run refresh "${IDLE_CLIENT}" "${rt}"
    [ "$(jq -r .error <<<"${output}")" = invalid_grant ]
}
