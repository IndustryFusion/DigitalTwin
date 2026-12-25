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
# The default users, the tenant admin and XANA's operator client on a running
# platform (openspec gh-1414-keycloak-xana-user-management, contracts/platform-identity):
# each default user signs in with the password of its Secret and gets its roles;
# tenant-admin holds only Tenant-Admin and must set a password first; operators
# sign in through xana-operator with the authorization code flow and PKCE, the
# way XANA does, with curl: authorization request with a S256 challenge, the
# login form, the redirect with the code, the exchange with verifier and secret.

NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=http://keycloak.local/auth
NGSILD_URL=http://ngsild.local/ngsi-ld/v1
OPERATOR_SECRET=keycloak-client-secret-xana-operator
# the local environment's redirect URI (helm/environment/default.yaml); curl does
# not follow it, so xana.local need not resolve
REDIRECT_URI=http://xana.local/api/auth/callback
# RFC 7636, appendix B
CODE_VERIFIER=dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
CODE_CHALLENGE=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM
TEST_USER=xana-operator-test-superuser
TEMP_PASSWORD=Xana-operator-temp-1
NEW_PASSWORD=Xana-operator-new-2

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

secret_value() {  # secret_value <secret> <key>
    kubectl -n "${NAMESPACE}" get "secret/$1" -o jsonpath="{.data.$2}" | base64 -d
}

user_password() {  # user_password <username>: from its Secret credential-iff-<username>
    secret_value "credential-iff-$1" password
}

admin_token() {
    curl -sf -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=admin-cli \
        --data-urlencode "username=$(secret_value keycloak-initial-admin username)" \
        --data-urlencode "password=$(secret_value keycloak-initial-admin password)" \
        | jq -r .access_token
}

admin_get() {  # admin_get <token> <path>: the admin API's answer
    curl -sf -H "Authorization: Bearer $1" "${KEYCLOAK_URL}/admin/realms/${REALM}$2"
}

user_id() {  # user_id <token> <username>
    admin_get "$1" "/users?username=$2&exact=true" | jq -r '.[0].id // empty'
}

operator_uuid() {  # operator_uuid <token>
    admin_get "$1" "/clients?clientId=$(secret_value "${OPERATOR_SECRET}" CLIENT_ID)" | jq -r '.[0].id'
}

password_grant() {  # password_grant <client> <username> <password> [client secret]: the token endpoint's answer
    local args=(--data-urlencode grant_type=password --data-urlencode "client_id=$1"
                --data-urlencode "username=$2" --data-urlencode "password=$3")
    [ $# -lt 4 ] || args+=(--data-urlencode "client_secret=$4")
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" "${args[@]}"
}

claims() {  # claims <token>: the token's payload as JSON
    local payload
    payload=$(cut -d. -f2 <<<"$1" | tr '_-' '/+')
    while [ $(( ${#payload} % 4 )) -ne 0 ]; do payload="${payload}="; done
    base64 -d <<<"${payload}" 2>/dev/null
}

# get <url>: GETs with the test's cookie jar, without following; body in $PAGE,
# prints "<status> <Location>"
get() {
    curl -s -b "${JAR}" -c "${JAR}" -o "${PAGE}" -D "${HEADERS}" -w '%{http_code}' "$1"
    printf ' %s' "$(grep -i '^location:' "${HEADERS}" | cut -d' ' -f2- | tr -d '\r')"
}

# post_form <url> <curl args...>: POSTs with the cookie jar, prints "<status> <Location>"
post_form() {
    local url=$1; shift
    curl -s -b "${JAR}" -c "${JAR}" -o "${PAGE}" -D "${HEADERS}" -w '%{http_code}' -X POST "$@" "${url}"
    printf ' %s' "$(grep -i '^location:' "${HEADERS}" | cut -d' ' -f2- | tr -d '\r')"
}

form_action() {  # form_action <form id>: the action URL of a form in $PAGE
    grep -o "id=\"$1\"[^>]*action=\"[^\"]*\"" "${PAGE}" | sed -e 's/.*action="//' -e 's/"$//' -e 's/&amp;/\&/g'
}

uri() {  # uri <text>: URL-encoded
    jq -rn --arg u "$1" '$u|@uri'
}

# auth_url [scope] [redirect uri] [challenge]: xana-operator's authorization request;
# an empty challenge leaves PKCE out
auth_url() {
    local scope=${1:-openid} redirect=${2:-${REDIRECT_URI}} challenge=${3-${CODE_CHALLENGE}}
    local url
    url="${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?client_id=$(uri "$(secret_value "${OPERATOR_SECRET}" CLIENT_ID)")"
    url="${url}&response_type=code&scope=$(uri "${scope}")&state=xana-operator-test&redirect_uri=$(uri "${redirect}")"
    [ -z "${challenge}" ] || url="${url}&code_challenge=${challenge}&code_challenge_method=S256"
    echo "${url}"
}

code_of() {  # code_of <redirect location>: its code parameter, empty without one
    grep -oE '[?&]code=[^&]+' <<<"$1" | sed 's/^.code=//'
}

# sign_in <username> <password> [scope]: the login form of an authorization request
# with PKCE; prints the redirect Location
sign_in() {
    local answer
    answer=$(get "$(auth_url "${3:-openid}")")
    [ "${answer%% *}" = 200 ] || { echo "authorization request: ${answer}" >&2; return 1; }
    answer=$(post_form "$(form_action kc-form-login)" --data-urlencode "username=$1" --data-urlencode "password=$2")
    [ "${answer%% *}" = 302 ] || { echo "login form: ${answer%% *}" >&2; return 1; }
    echo "${answer#* }"
}

exchange() {  # exchange <code> [verifier]: the token endpoint's answer to the code exchange; no verifier without $2
    local args=(--data-urlencode grant_type=authorization_code
                --data-urlencode "client_id=$(secret_value "${OPERATOR_SECRET}" CLIENT_ID)"
                --data-urlencode "client_secret=$(secret_value "${OPERATOR_SECRET}" CLIENT_SECRET)"
                --data-urlencode "code=$1" --data-urlencode "redirect_uri=${REDIRECT_URI}")
    [ $# -lt 2 ] || args+=(--data-urlencode "code_verifier=$2")
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" "${args[@]}"
}

operator_tokens() {  # operator_tokens <username> <password> [scope]: the tokens of a full sign-in
    local location code
    location=$(sign_in "$1" "$2" "${3:-openid}") || return 1
    [[ "${location}" == "${REDIRECT_URI}"* ]] || { echo "redirected to ${location}" >&2; return 1; }
    code=$(code_of "${location}")
    [ -n "${code}" ] || { echo "no code in ${location}" >&2; return 1; }
    exchange "${code}" "${CODE_VERIFIER}"
}

delete_test_user() {  # delete_test_user <admin token>
    local id
    id=$(user_id "$1" "${TEST_USER}")
    [ -z "${id}" ] || curl -sf -X DELETE -H "Authorization: Bearer $1" "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${id}"
}

setup_file() {
    delete_test_user "$(admin_token)"
}

teardown_file() {
    delete_test_user "$(admin_token)" || true
}

setup() {
    JAR="${BATS_TEST_TMPDIR}/cookies"
    PAGE="${BATS_TEST_TMPDIR}/page.html"
    HEADERS="${BATS_TEST_TMPDIR}/headers"
}

# ---------------------------------------------------------------------------
# The default users
# ---------------------------------------------------------------------------

@test "factory-admin signs in with the password of its Secret and holds Factory-Admin on scorpio and fuseki" {
    [ "$(secret_value credential-iff-factory-admin username)" = factory-admin ]
    token=$(password_grant scorpio factory-admin "$(user_password factory-admin)" | jq -r .access_token)
    c=$(claims "${token}")
    jq -e '.resource_access.scorpio.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
    jq -e '.resource_access.fuseki.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
}

@test "factory-reader signs in and holds Factory-Reader on scorpio and fuseki, not Factory-Admin" {
    token=$(password_grant scorpio factory-reader "$(user_password factory-reader)" | jq -r .access_token)
    c=$(claims "${token}")
    jq -e '.resource_access.scorpio.roles | index("Factory-Reader")' <<<"${c}" > /dev/null
    jq -e '.resource_access.fuseki.roles | index("Factory-Reader")' <<<"${c}" > /dev/null
    run jq -e '[.resource_access[].roles[]] | index("Factory-Admin")' <<<"${c}"
    [ "${status}" -ne 0 ]
}

@test "kms-deployer-user signs in and holds the realm role kms-admin and no scorpio role" {
    token=$(password_grant scorpio kms-deployer-user "$(user_password kms-deployer-user)" | jq -r .access_token)
    c=$(claims "${token}")
    jq -e '.realm_access.roles | index("kms-admin")' <<<"${c}" > /dev/null
    [ "$(jq -c '.resource_access.scorpio.roles // []' <<<"${c}")" = '[]' ]
}

# ---------------------------------------------------------------------------
# The tenant admin
# ---------------------------------------------------------------------------

@test "tenant-admin has the required action UPDATE_PASSWORD and no platform role but Tenant-Admin" {
    token=$(admin_token)
    id=$(user_id "${token}" tenant-admin)
    [ -n "${id}" ]
    [ "$(secret_value credential-iff-tenant-admin username)" = tenant-admin ]
    admin_get "${token}" "/users/${id}" | jq -e '.requiredActions | index("UPDATE_PASSWORD")' > /dev/null
    mappings=$(admin_get "${token}" "/users/${id}/role-mappings")
    # Keycloak's default roles aside
    [ "$(jq -c '[.realmMappings[]?.name] - ["default-roles-iff", "offline_access", "uma_authorization"]' <<<"${mappings}")" = '["Tenant-Admin"]' ]
    [ "$(jq -c '.clientMappings // {} | keys - ["account"]' <<<"${mappings}")" = '[]' ]
}

@test "tenant-admin's one-time password gives no token by itself" {
    run password_grant scorpio tenant-admin "$(user_password tenant-admin)"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    [ "$(jq -r .error <<<"${output}")" = invalid_grant ]
    [[ "$(jq -r .error_description <<<"${output}")" == *"not fully set up"* ]]
}

@test "a superuser with a one-time password sets a new one at the first sign-in through xana-operator" {
    token=$(admin_token)
    curl -sf -X POST -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users" \
        -d "{\"username\":\"${TEST_USER}\",\"email\":\"${TEST_USER}@example.com\",\"firstName\":\"Xana\",\"lastName\":\"Operator\",\"emailVerified\":true,\"enabled\":true,\"requiredActions\":[\"UPDATE_PASSWORD\"],\"credentials\":[{\"type\":\"password\",\"value\":\"${TEMP_PASSWORD}\",\"temporary\":true}]}"
    id=$(user_id "${token}" "${TEST_USER}")
    curl -sf -X POST -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${id}/role-mappings/realm" -d "[$(admin_get "${token}" /roles/Tenant-Admin)]"

    location=$(sign_in "${TEST_USER}" "${TEMP_PASSWORD}")
    # the required action UPDATE_PASSWORD: Keycloak's update-password page, not XANA,
    # in the theme xana
    run get "${location}"
    [ "${output%% *}" = 200 ]
    grep -q 'name="password-new"' "${PAGE}"
    grep -qF 'data-login-theme="xana"' "${PAGE}"
    grep -qF 'Set your own password to continue to XANA' "${PAGE}"
    run post_form "$(form_action kc-passwd-update-form)" \
        --data-urlencode "password-new=${NEW_PASSWORD}" --data-urlencode "password-confirm=${NEW_PASSWORD}"
    [ "${output%% *}" = 302 ]
    [[ "${output#* }" == "${REDIRECT_URI}"* ]]
    answer=$(exchange "$(code_of "${output#* }")" "${CODE_VERIFIER}")
    jq -e '.realm_access.roles | index("Tenant-Admin")' <<<"$(claims "$(jq -r .access_token <<<"${answer}")")" > /dev/null
}

# ---------------------------------------------------------------------------
# xana-operator
# ---------------------------------------------------------------------------

@test "xana-operator is confidential, with only the standard flow, PKCE S256 and the configured redirect URIs" {
    token=$(admin_token)
    c=$(admin_get "${token}" "/clients/$(operator_uuid "${token}")")
    [ "$(jq -c '{publicClient, standardFlowEnabled, implicitFlowEnabled, directAccessGrantsEnabled, serviceAccountsEnabled, fullScopeAllowed}' <<<"${c}")" \
        = '{"publicClient":false,"standardFlowEnabled":true,"implicitFlowEnabled":false,"directAccessGrantsEnabled":false,"serviceAccountsEnabled":false,"fullScopeAllowed":false}' ]
    [ "$(jq -r '.attributes["pkce.code.challenge.method"]' <<<"${c}")" = S256 ]
    [ "$(jq -c .redirectUris <<<"${c}")" = "[\"${REDIRECT_URI}\"]" ]
}

@test "an operator's sign-in page is the theme xana's" {
    run get "$(auth_url)"
    [ "${output%% *}" = 200 ]
    grep -qF 'data-login-theme="xana"' "${PAGE}"
    grep -qE '/resources/[^"]+/login/xana/css/xana\.css' "${PAGE}"
    grep -qF '<title>Sign in to XANA</title>' "${PAGE}"
    grep -q 'id="kc-form-login"' "${PAGE}"
    run grep -q '/login/fusion/' "${PAGE}"
    [ "${status}" -ne 0 ]
    # nothing from outside Keycloak
    run grep -oE '(href|src)="https?://[^"]+"' "${PAGE}"
    [ "${status}" -ne 0 ]
}

@test "another client's sign-in page keeps the realm's theme fusion" {
    local account="${KEYCLOAK_URL}/realms/${REALM}/account/"
    run get "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?client_id=account-console&response_type=code&scope=openid&state=theme-test&redirect_uri=$(uri "${account}")&code_challenge=${CODE_CHALLENGE}&code_challenge_method=S256"
    [ "${output%% *}" = 200 ]
    grep -q 'id="kc-form-login"' "${PAGE}"
    grep -q '/login/fusion/' "${PAGE}"
    run grep -qE 'data-login-theme="xana"|/login/xana/' "${PAGE}"
    [ "${status}" -ne 0 ]
}

@test "xana-operator has the login theme xana, and the realm keeps fusion" {
    token=$(admin_token)
    [ "$(admin_get "${token}" "/clients/$(operator_uuid "${token}")" | jq -r .attributes.login_theme)" = xana ]
    [ "$(admin_get "${token}" "" | jq -r .loginTheme)" = fusion ]
}

@test "xana-operator has offline_access neither as a default nor as an optional scope" {
    token=$(admin_token)
    uuid=$(operator_uuid "${token}")
    for kind in default-client-scopes optional-client-scopes; do
        run jq -e 'map(.name) | index("offline_access")' <<<"$(admin_get "${token}" "/clients/${uuid}/${kind}")"
        [ "${status}" -ne 0 ]
    done
}

@test "an operator signs in with code and PKCE, and the token carries the operator's claims" {
    answer=$(operator_tokens factory-admin "$(user_password factory-admin)")
    access=$(jq -r .access_token <<<"${answer}")
    [ -n "${access}" ] && [ "${access}" != null ]
    c=$(claims "${access}")
    jq -e '.resource_access.scorpio.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
    jq -e '.resource_access.fuseki.roles | index("Factory-Admin")' <<<"${c}" > /dev/null
    jq -e '.aud | if type == "array" then . else [.] end | index("mqtt-broker")' <<<"${c}" > /dev/null
    [ -n "$(jq -r '.role // empty' <<<"${c}")" ]
    [ "$(jq -r .preferred_username <<<"${c}")" = factory-admin ]
    [ "$(jq -r .email <<<"${c}")" = factory-admin@example.com ]
    [ "$(jq -r .azp <<<"${c}")" = "$(secret_value "${OPERATOR_SECRET}" CLIENT_ID)" ]
    # the user's id, which XANA names the operator by (also without the client scope basic)
    [ "$(jq -r '.sub // empty' <<<"${c}")" = "$(user_id "$(admin_token)" factory-admin)" ]
    # only the platform's roles: no offline_access, no realm-management
    run jq -e '.realm_access.roles // [] | index("offline_access")' <<<"${c}"
    [ "${status}" -ne 0 ]
    run jq -e '.resource_access | has("realm-management")' <<<"${c}"
    [ "${status}" -ne 0 ]
}

@test "an operator's refresh token is not an offline token, also when offline_access is asked for" {
    answer=$(operator_tokens factory-reader "$(user_password factory-reader)")
    [ "$(jq -r .typ <<<"$(claims "$(jq -r .refresh_token <<<"${answer}")")")" = Refresh ]
    # Keycloak either refuses the scope at the authorization request (Keycloak 25 does: a redirect
    # back with error=invalid_scope, before any login form) or ignores it; it never issues an
    # offline token
    rm -f "${JAR}"
    first=$(get "$(auth_url "openid offline_access")")
    if [ "${first%% *}" = 302 ]; then
        location=${first#* }
        [[ "${location}" == "${REDIRECT_URI}"*"error=invalid_scope"* ]]
        [ -z "$(code_of "${location}")" ]
    else
        [ "${first%% *}" = 200 ]
        answer=$(post_form "$(form_action kc-form-login)" --data-urlencode username=factory-reader \
            --data-urlencode "password=$(user_password factory-reader)")
        [ "${answer%% *}" = 302 ]
        code=$(code_of "${answer#* }")
        [ -n "${code}" ]
        answer=$(exchange "${code}" "${CODE_VERIFIER}")
        [ "$(jq -r .typ <<<"$(claims "$(jq -r .refresh_token <<<"${answer}")")")" = Refresh ]
    fi
}

@test "the broker accepts an operator's token" {
    answer=$(operator_tokens factory-reader "$(user_password factory-reader)")
    status=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(jq -r .access_token <<<"${answer}")" "${NGSILD_URL}/types")
    [ "${status}" = 200 ]
}

@test "a code exchange without the code verifier is refused" {
    location=$(sign_in factory-reader "$(user_password factory-reader)")
    code=$(code_of "${location}")
    [ -n "${code}" ]
    answer=$(exchange "${code}")
    [ "$(jq -r '.access_token // "none"' <<<"${answer}")" = none ]
    [ "$(jq -r .error <<<"${answer}")" = invalid_grant ]
}

@test "an authorization request without PKCE gets no code" {
    run get "$(auth_url openid "${REDIRECT_URI}" "")"
    [ -z "$(code_of "${output#* }")" ]
    # Keycloak answers with an error, on its page or at the redirect URI
    if [ "${output%% *}" = 302 ]; then
        [[ "${output#* }" == *"error=invalid_request"* ]]
    else
        [ "${output%% *}" = 400 ]
    fi
}

@test "a redirect URI that is not configured is refused" {
    run get "$(auth_url openid "http://xana.local.attacker.example/api/auth/callback")"
    [ "${output%% *}" = 400 ]
    [ -z "${output#* }" ]
    grep -qi 'redirect_uri' "${PAGE}"
}

@test "xana-operator has no password grant" {
    run password_grant "$(secret_value "${OPERATOR_SECRET}" CLIENT_ID)" factory-reader \
        "$(user_password factory-reader)" "$(secret_value "${OPERATOR_SECRET}" CLIENT_SECRET)"
    [ "$(jq -r '.access_token // "none"' <<<"${output}")" = none ]
    [ "$(jq -r .error <<<"${output}")" = unauthorized_client ]
}
