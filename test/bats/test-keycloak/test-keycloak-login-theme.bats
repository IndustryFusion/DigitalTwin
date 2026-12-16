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
# The realm's login theme fusion renders Keycloak's standard sign-in pages, so a
# user with a temporary password can set their own: sign in at the account
# console (authorization code flow with PKCE), get the update-password page,
# set a new password; afterwards the new password works and the old one not.
# KEYCLOAK_URL, KEYCLOAK_ADMIN_USER and KEYCLOAK_ADMIN_PASSWORD may be set to
# run the tests against a Keycloak outside the cluster.

NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth}
CLIENT_ID=scorpio
TEST_USER=login-theme-test-user
TEST_EMAIL=login-theme-test-user@example.com
TEMP_PASSWORD=Login-theme-temp-1
NEW_PASSWORD=Login-theme-new-2
REDIRECT_URI="${KEYCLOAK_URL}/realms/${REALM}/account/"
# RFC 7636, appendix B
CODE_VERIFIER=dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
CODE_CHALLENGE=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

admin_token() {
    local user="${KEYCLOAK_ADMIN_USER:-}" password="${KEYCLOAK_ADMIN_PASSWORD:-}"
    if [ -z "${user}" ]; then
        user=$(kubectl -n "${NAMESPACE}" get secret/keycloak-initial-admin -o jsonpath='{.data.username}' | base64 -d)
        password=$(kubectl -n "${NAMESPACE}" get secret/keycloak-initial-admin -o jsonpath='{.data.password}' | base64 -d)
    fi
    curl -sf -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=admin-cli \
        --data-urlencode "username=${user}" --data-urlencode "password=${password}" \
        | jq -r .access_token
}

delete_test_user() {  # delete_test_user <admin token>
    local id
    id=$(curl -sf -H "Authorization: Bearer $1" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users?username=${TEST_USER}&exact=true" | jq -r '.[0].id // empty')
    [ -z "${id}" ] || curl -sf -X DELETE -H "Authorization: Bearer $1" "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${id}"
}

password_grant_status() {  # password_grant_status <password>: HTTP status of the password grant
    curl -s -o /dev/null -w '%{http_code}' -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode "client_id=${CLIENT_ID}" \
        --data-urlencode "username=${TEST_USER}" --data-urlencode "password=$1"
}

# get <url>: GETs with the test's cookie jar; body in $PAGE, status printed
get() {
    curl -s -b "${JAR}" -c "${JAR}" -o "${PAGE}" -w '%{http_code}' "$1"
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

auth_url() {
    echo "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?client_id=account-console&response_type=code&scope=openid&state=login-theme-test&redirect_uri=$(jq -rn --arg u "${REDIRECT_URI}" '$u|@uri')&code_challenge=${CODE_CHALLENGE}&code_challenge_method=S256"
}

set_reset_password_allowed() {  # set_reset_password_allowed <admin token> <true|false>
    curl -sf -X PUT -H "Authorization: Bearer $1" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}" -d "{\"resetPasswordAllowed\":$2}"
}

setup_file() {
    local token
    token=$(admin_token)
    # The forgot-password page exists only in a realm that allows resetting a
    # password. The theme is under test here; whether the platform offers
    # "forgot password" is a product choice of its own (it needs SMTP), so the
    # test allows it for its run only and teardown_file puts the realm's own
    # setting back, also after a failed test.
    curl -sf -H "Authorization: Bearer ${token}" "${KEYCLOAK_URL}/admin/realms/${REALM}" \
        | jq -r '.resetPasswordAllowed // false' > "${BATS_FILE_TMPDIR}/reset-password-allowed"
    set_reset_password_allowed "${token}" true
    delete_test_user "${token}"
    curl -sf -X POST -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
        "${KEYCLOAK_URL}/admin/realms/${REALM}/users" \
        -d "{\"username\":\"${TEST_USER}\",\"email\":\"${TEST_EMAIL}\",\"firstName\":\"Login\",\"lastName\":\"Theme\",\"emailVerified\":true,\"enabled\":true,\"requiredActions\":[\"UPDATE_PASSWORD\"],\"credentials\":[{\"type\":\"password\",\"value\":\"${TEMP_PASSWORD}\",\"temporary\":true}]}"
}

teardown_file() {
    local token previous
    token=$(admin_token)
    delete_test_user "${token}" || true
    previous=$(cat "${BATS_FILE_TMPDIR}/reset-password-allowed" 2>/dev/null)
    if [ -n "${previous}" ]; then
        set_reset_password_allowed "${token}" "${previous}" || true
    fi
}

setup() {
    JAR="${BATS_TEST_TMPDIR}/cookies"
    PAGE="${BATS_TEST_TMPDIR}/page.html"
    HEADERS="${BATS_TEST_TMPDIR}/headers"
}

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@test "the login page renders" {
    run get "$(auth_url)"
    [ "${output}" = "200" ]
    grep -q 'id="kc-form-login"' "${PAGE}"
    # a username that isn't an e-mail address must pass the browser's check: a text field, not type=email
    grep -Eq '<input[^>]*type="text"[^>]*name="username"' "${PAGE}"
    if grep -Eq '<input[^>]*type="email"[^>]*name="username"' "${PAGE}"; then return 1; fi
}

# resources_load: every stylesheet, script and image $PAGE names is served
resources_load() {
    local urls url
    urls=$(grep -oE '(href|src)="[^"]*/resources/[^"]+"' "${PAGE}" | sed -e 's/^[a-z]*="//' -e 's/"$//' | sort -u)
    [ -n "${urls}" ]
    while IFS= read -r url; do
        [[ "${url}" == http* ]] || url="${KEYCLOAK_URL%/auth}${url}"
        [ "$(curl -s -o /dev/null -w '%{http_code}' "${url}")" = 200 ] || { echo "not served: ${url}"; return 1; }
    done <<<"${urls}"
}

@test "every resource the login pages of fusion and xana name is served" {
    get "$(auth_url)" > /dev/null
    grep -q 'patternfly' "${PAGE}"
    resources_load
    run get "$(auth_url | sed -e 's/client_id=account-console/client_id=xana-operator/' \
        -e "s|redirect_uri=[^&]*|redirect_uri=$(jq -rn '"http://xana.local/api/auth/callback"|@uri')|")"
    [ "${output}" = "200" ]
    grep -q 'data-login-theme="xana"' "${PAGE}"
    resources_load
}

@test "the forgot-password page renders" {
    get "$(auth_url)" > /dev/null
    run get "${KEYCLOAK_URL}/realms/${REALM}/login-actions/reset-credentials?client_id=account-console"
    [ "${output}" = "200" ]
    grep -q 'id="kc-reset-password-form"' "${PAGE}"
}

@test "the error page renders" {
    run get "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?client_id=no-such-client&response_type=code&redirect_uri=x"
    [ "${output}" = "400" ]
    grep -q 'kc-error-message' "${PAGE}"
}

@test "a user with a plain username and a temporary password sets a new one, and only the new one works" {
    run get "$(auth_url)"
    [ "${output}" = "200" ]

    run post_form "$(form_action kc-form-login)" \
        --data-urlencode "username=${TEST_USER}" --data-urlencode "password=${TEMP_PASSWORD}"
    [ "${output%% *}" = "302" ]

    # the required action UPDATE_PASSWORD: Keycloak's update-password page
    run get "${output#* }"
    [ "${output}" = "200" ]
    grep -q 'name="password-new"' "${PAGE}"

    run post_form "$(form_action kc-passwd-update-form)" \
        --data-urlencode "password-new=${NEW_PASSWORD}" --data-urlencode "password-confirm=${NEW_PASSWORD}"
    [ "${output%% *}" = "302" ]
    [[ "${output#* }" == "${REDIRECT_URI}"*"code="* ]]

    local code
    code=$(sed -e 's/.*[?&]code=//' -e 's/&.*//' <<<"${output#* }")
    run curl -s -o /dev/null -w '%{http_code}' -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=authorization_code --data-urlencode client_id=account-console \
        --data-urlencode "code=${code}" --data-urlencode "redirect_uri=${REDIRECT_URI}" \
        --data-urlencode "code_verifier=${CODE_VERIFIER}"
    [ "${output}" = "200" ]

    run password_grant_status "${NEW_PASSWORD}"
    [ "${output}" = "200" ]
    run password_grant_status "${TEMP_PASSWORD}"
    [ "${output}" = "400" ]
}
