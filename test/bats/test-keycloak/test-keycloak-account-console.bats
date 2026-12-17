#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# The account console of the platform's realm (openspec helm/keycloak-account-console,
# gh-1496): it opens, a user changes their password there and nothing else, at no door:
# not in the console, not through Keycloak's account API and not with a sign-in address
# that starts an action (kc_action). Administrators still change users, and a machine a
# user has onboarded stays signed in.
# KEYCLOAK_URL, KEYCLOAK_ADMIN_USER, KEYCLOAK_ADMIN_PASSWORD and USER_ADMIN_SECRET may be
# set to run the tests against a Keycloak outside the cluster, and RUN_JOB to a command that
# runs the Job for a list of second factors there.

bats_require_minimum_version 1.5.0

NAMESPACE=iff
REALM=iff
KEYCLOAK_URL=${KEYCLOAK_URL:-http://keycloak.local/auth}
PREFIX=account-console-test-
PASSWORD=Account-console-1
NEW_PASSWORD=Account-console-2
CONSOLE="${KEYCLOAK_URL}/realms/${REALM}/account/"
# RFC 7636, appendix B
CODE_VERIFIER=dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
CODE_CHALLENGE=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM
TEST_JOB=keycloak-account-console-test

secret_value() {  # secret_value <secret> <key>
    kubectl -n "${NAMESPACE}" get "secret/$1" -o jsonpath="{.data.$2}" | base64 -d
}

token() {  # token <realm> <field=value>...: the token endpoint's answer
    local realm=$1 args=() f
    shift
    for f in "$@"; do args+=(--data-urlencode "${f}"); done
    curl -s -X POST "${KEYCLOAK_URL}/realms/${realm}/protocol/openid-connect/token" "${args[@]}"
}

admin_token() {
    local user="${KEYCLOAK_ADMIN_USER:-}" password="${KEYCLOAK_ADMIN_PASSWORD:-}"
    [ -n "${user}" ] || user=$(secret_value keycloak-initial-admin username)
    [ -n "${password}" ] || password=$(secret_value keycloak-initial-admin password)
    token master grant_type=password client_id=admin-cli "username=${user}" "password=${password}" | jq -r .access_token
}

api() {  # api <method> <path> [body]: the admin API with the master realm's administrator; fails on an HTTP error
    local args=(-sf -X "$1" -H "Authorization: Bearer ${TOKEN}")
    [ $# -lt 3 ] || args+=(-H "Content-Type: application/json" -d "$3")
    curl "${args[@]}" "${KEYCLOAK_URL}/admin/realms/${REALM}$2"
}

user_id() {
    api GET "/users?username=${PREFIX}$1&exact=true" | jq -r '.[0].id // empty'
}

email_and_name() {  # email_and_name <user>: as the administrator sees them
    api GET "/users/$(user_id "$1")" | jq -c '[.email, .firstName, .lastName]'
}

create_user() {  # create_user <name> <temporary password?> <with e-mail and name?>
    api POST /users "$(jq -nc --arg n "${PREFIX}$1" --arg p "${PASSWORD}" --argjson t "$2" --argjson e "$3" \
        '{username: $n, enabled: true, credentials: [{type: "password", value: $p, temporary: $t}]}
         + (if $t then {requiredActions: ["UPDATE_PASSWORD"]} else {} end)
         + (if $e then {email: "\($n)@example.com", firstName: "Account", lastName: "Console", emailVerified: true} else {} end)')"
}

delete_users() {
    local id
    for id in $(api GET "/users?search=${PREFIX}&max=50" | jq -r '.[].id'); do api DELETE "/users/${id}" || true; done
}

signs_in() {  # signs_in <user> <password>: yes or no, with the password grant
    token "${REALM}" grant_type=password client_id=scorpio "username=${PREFIX}$1" "password=$2" \
        | jq -r 'if .access_token then "yes" else "no" end'
}

get() {  # get <url>: GETs with the test's cookies; the page is in PAGE, prints "<status> <address after redirects>"
    curl -s -L -b "${JAR}" -c "${JAR}" -o "${PAGE}" -w '%{http_code} %{url_effective}' "$1"
}

post_form() {  # post_form <form id> <field=value>...: posts a form of PAGE, follows redirects, prints as get does
    local action args=() f
    action=$(grep -oE "<form[^>]*id=\"$1\"[^>]*>" "${PAGE}" | grep -oE 'action="[^"]*"' | sed -e 's/^action="//' -e 's/"$//' -e 's/&amp;/\&/g')
    [ -n "${action}" ] || { echo "no form $1"; return 1; }
    shift
    for f in "$@"; do args+=(--data-urlencode "${f}"); done
    curl -s -L -b "${JAR}" -c "${JAR}" -o "${PAGE}" -w '%{http_code} %{url_effective}' "${args[@]}" "${action}"
}

auth_url() {  # auth_url [kc_action]: the sign-in address the console uses
    local uri
    uri=$(jq -rn --arg u "${CONSOLE}" '$u | @uri')
    echo "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/auth?client_id=account-console&response_type=code&scope=openid&state=test&redirect_uri=${uri}&code_challenge=${CODE_CHALLENGE}&code_challenge_method=S256${1:+&kc_action=$1}"
}

console_sign_in() {  # console_sign_in <user> <password>: signs in to the console, prints the final address
    get "$(auth_url)" > /dev/null
    post_form kc-form-login "username=${PREFIX}$1" "password=$2"
}

start_action() {  # start_action <user> <password> <kc_action>: opens the action's sign-in address, prints as get does
    local out
    out=$(get "$(auth_url "$3")")
    # for some actions Keycloak wants the password again when the sign-in is some seconds old
    if grep -q 'id="kc-form-login"' "${PAGE}"; then
        out=$(post_form kc-form-login "username=${PREFIX}$1" "password=$2")
    fi
    echo "${out}"
}

console_token() {  # console_token: the console's access token for the user who is signed in
    local code
    code=$(get "$(auth_url)" | grep -oE '[?&]code=[^&]+' | cut -d= -f2)
    token "${REALM}" grant_type=authorization_code client_id=account-console "code=${code}" "redirect_uri=${CONSOLE}" \
        "code_verifier=${CODE_VERIFIER}" | jq -r '.access_token // empty'
}

account() {  # account <token> <method> <path> [body]: the account API; prints the status, the answer is in ANSWER
    local args=(-s -o "${ANSWER}" -w '%{http_code}' -X "$2" -H "Authorization: Bearer $1" -H 'Accept: application/json')
    [ $# -lt 4 ] || args+=(-H 'Content-Type: application/json' -d "$4")
    curl "${args[@]}" "${CONSOLE}$3"
}

onboard() {  # onboard <user> <password>: the refresh token of a machine's sign-in
    token "${REALM}" grant_type=password client_id=device "username=${PREFIX}$1" "password=$2" | jq -r .refresh_token
}

machine() {  # machine <refresh token>: signed-in or out
    token "${REALM}" grant_type=refresh_token client_id=device "refresh_token=$1" \
        | jq -r 'if .access_token then "signed in" else "signed out" end'
}

upgrade_with() {  # upgrade_with <JSON list of second factors>: runs the upgrade's Job of an installation that lists them
    if [ -n "${RUN_JOB:-}" ]; then
        ${RUN_JOB} "$1"
        return
    fi
    kubectl -n "${NAMESPACE}" delete job "${TEST_JOB}" --ignore-not-found --wait
    # the running release's own values, with another list
    helm -n "${NAMESPACE}" get values keycloak -o yaml > "${BATS_TEST_TMPDIR}/values.yaml"
    helm template keycloak "${BATS_TEST_DIRNAME}/../../../helm/charts/keycloak" -n "${NAMESPACE}" \
            -f "${BATS_TEST_TMPDIR}/values.yaml" --set-json "keycloak.account.secondFactors=$1" --show-only templates/xana-identity-job.yaml \
        | yq "select(.kind == \"Job\") | .metadata.name = \"${TEST_JOB}\" | del(.metadata.annotations)" \
        | kubectl -n "${NAMESPACE}" apply -f -
    kubectl -n "${NAMESPACE}" wait --for=condition=complete "job/${TEST_JOB}" --timeout=600s
    kubectl -n "${NAMESPACE}" delete job "${TEST_JOB}" --wait
}

totp() {  # totp <secret>: the one-time code of this moment, for the secret as Keycloak's page holds it
    python3 -c 'import hashlib, hmac, struct, sys, time
h = hmac.new(sys.argv[1].encode(), struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
o = h[19] & 15
print("%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7fffffff) % 1000000))' "$1"
}

setup_file() {
    TOKEN=$(admin_token)
    delete_users
}

teardown_file() {
    TOKEN=$(admin_token)
    delete_users
}

setup() {
    JAR="${BATS_TEST_TMPDIR}/cookies"
    PAGE="${BATS_TEST_TMPDIR}/page.html"
    ANSWER="${BATS_TEST_TMPDIR}/answer"
    TOKEN=$(admin_token)
}

@test "the console opens for a user without any account role: the page is the console, and it may read the account" {
    create_user plain false true
    # as the users of the realm import: not even the realm's default role
    id=$(user_id plain)
    api DELETE "/users/${id}/role-mappings/realm" "[$(api GET "/roles/default-roles-${REALM}")]"
    run console_sign_in plain "${PASSWORD}"
    [[ "${output}" == "200 ${CONSOLE}"* ]]
    # Keycloak's console, not the notice of a theme without one
    grep -qE '/resources/[^"]+/account/fusion/' "${PAGE}"
    grep -qE '<script[^>]*type="module"[^>]*src="[^"]+"' "${PAGE}"
    script=$(grep -oE '<script[^>]*type="module"[^>]*src="[^"]+"' "${PAGE}" | head -1 | sed -e 's/.*src="//' -e 's/"$//')
    [[ "${script}" == http* ]] || script="${KEYCLOAK_URL%/auth}${script}"
    [ "$(curl -s -o /dev/null -w '%{http_code}' "${script}")" = 200 ]
    t=$(console_token)
    [ "$(account "${t}" GET '?userProfileMetadata=true')" = 200 ]
    [ "$(jq -r .username "${ANSWER}")" = "${PREFIX}plain" ]
}

@test "the console's menu and logo are the platform's" {
    get "${CONSOLE}" > /dev/null
    create_user menu false true
    console_sign_in menu "${PASSWORD}" > /dev/null
    base=$(grep -oE '/[^"]*resources/[^"/]+/account/fusion' "${PAGE}" | head -1)
    [ -n "${base}" ]
    [ "$(curl -s "${KEYCLOAK_URL%/auth}${base}/content.json" | jq -c '[.. | .path? // empty]')" = '["","account-security/signing-in"]' ]
    [ "$(curl -s -o /dev/null -w '%{http_code}' "${KEYCLOAK_URL%/auth}${base}/img/industryfusion-logo-light.svg")" = 200 ]
    grep -q 'industryfusion-logo-light.svg' "${PAGE}"
}

@test "a user changes the password through the console; the old one no longer signs in, a machine stays signed in" {
    create_user change false true
    m=$(onboard change "${PASSWORD}")
    console_sign_in change "${PASSWORD}" > /dev/null
    # what the console's button Update opens
    run get "$(auth_url UPDATE_PASSWORD)"
    [ "${output%% *}" = 200 ]
    # signing out other devices is offered and not preset
    grep -qE '<input[^>]*name="logout-sessions"' "${PAGE}"
    run ! grep -qE '<input[^>]*name="logout-sessions"[^>]*checked' "${PAGE}"
    run post_form kc-passwd-update-form "password-new=${NEW_PASSWORD}" "password-confirm=${NEW_PASSWORD}"
    [[ "${output}" == "200 ${CONSOLE}"*"kc_action_status=success"* ]]
    [ "$(signs_in change "${NEW_PASSWORD}")" = yes ]
    [ "$(signs_in change "${PASSWORD}")" = no ]
    [ "$(machine "${m}")" = "signed in" ]
}

@test "the first sign-in with a one-time password leads through a new one to the console, also without an e-mail" {
    create_user first true false
    [ "$(signs_in first "${PASSWORD}")" = no ]
    run console_sign_in first "${PASSWORD}"
    [ "${output%% *}" = 200 ]
    grep -q 'id="kc-passwd-update-form"' "${PAGE}"
    run post_form kc-passwd-update-form "password-new=${NEW_PASSWORD}" "password-confirm=${NEW_PASSWORD}"
    [[ "${output}" == "200 ${CONSOLE}"* ]]
    [ "$(signs_in first "${NEW_PASSWORD}")" = yes ]
}

@test "a user changes neither e-mail nor name: not through the account API, not with a sign-in address" {
    create_user fixed false true
    before=$(email_and_name fixed)
    console_sign_in fixed "${PASSWORD}" > /dev/null
    t=$(console_token)
    [ "$(account "${t}" GET '')" = 200 ]
    changed=$(jq -c '.email = "changed@example.com" | .firstName = "Changed"' "${ANSWER}")
    [ "$(account "${t}" POST '' "${changed}")" = 403 ]
    # a user who holds manage-account, with a token of another client: the profile decides
    a=$(api GET '/clients?clientId=account' | jq -r '.[0].id')
    api POST "/users/$(user_id fixed)/role-mappings/clients/${a}" "[$(api GET "/clients/${a}/roles/manage-account")]"
    o=$(token "${REALM}" grant_type=password client_id=scorpio "username=${PREFIX}fixed" "password=${PASSWORD}" | jq -r .access_token)
    [ "$(account "${o}" POST '' "${changed}")" = 400 ]
    # the sign-in address that opens Keycloak's profile form for everyone
    run get "$(auth_url UPDATE_PROFILE)"
    [ "${output%% *}" = 200 ]
    # its fields are read-only; send them all the same
    post_form kc-update-profile-form email=changed@example.com firstName=Changed lastName=Changed > /dev/null
    [ "$(email_and_name fixed)" = "${before}" ]
}

@test "no sign-in address sets up a second factor, links an account or deletes it" {
    create_user factor false true
    console_sign_in factor "${PASSWORD}" > /dev/null
    for action in CONFIGURE_TOTP CONFIGURE_RECOVERY_AUTHN_CODES webauthn-register webauthn-register-passwordless \
            delete_credential delete_account; do
        run start_action factor "${PASSWORD}" "${action}"
        # Keycloak goes straight back to the console
        [[ "${output}" == *"kc_action_status=error"* ]] || { echo "${action}: ${output}"; false; }
    done
    [ -n "$(user_id factor)" ]
    [ "$(api GET "/users/$(user_id factor)/credentials" | jq -c 'map(.type)')" = '["password"]' ]
}

@test "the console's token ends no session, also of a user who holds manage-account, and a machine stays signed in" {
    create_user session false true
    a=$(api GET '/clients?clientId=account' | jq -r '.[0].id')
    api POST "/users/$(user_id session)/role-mappings/clients/${a}" "[$(api GET "/clients/${a}/roles/manage-account")]"
    m=$(onboard session "${PASSWORD}")
    console_sign_in session "${PASSWORD}" > /dev/null
    t=$(console_token)
    [ "$(account "${t}" DELETE 'sessions?current=false')" = 403 ]
    [ "$(machine "${m}")" = "signed in" ]
}

@test "a new user's token of another client ends no session either" {
    create_user other false true
    m=$(onboard other "${PASSWORD}")
    o=$(token "${REALM}" grant_type=password client_id=scorpio "username=${PREFIX}other" "password=${PASSWORD}" | jq -r .access_token)
    [ "$(account "${o}" DELETE 'sessions?current=false')" = 403 ]
    [ "$(machine "${m}")" = "signed in" ]
}

@test "xana-user-admin still changes a user's e-mail, name and password" {
    create_user managed false true
    id=$(user_id managed)
    secret="${USER_ADMIN_SECRET:-$(secret_value keycloak-client-secret-xana-user-admin CLIENT_SECRET)}"
    TOKEN=$(token "${REALM}" grant_type=client_credentials client_id=xana-user-admin "client_secret=${secret}" | jq -r .access_token)
    api PUT "/users/${id}" "$(api GET "/users/${id}" | jq -c '.email = "managed@example.com" | .firstName = "Managed"')"
    api PUT "/users/${id}/reset-password" "{\"type\":\"password\",\"value\":\"${NEW_PASSWORD}\",\"temporary\":false}"
    TOKEN=$(admin_token)
    [ "$(email_and_name managed)" = '["managed@example.com","Managed","Console"]' ]
    [ "$(signs_in managed "${NEW_PASSWORD}")" = yes ]
}

@test "an installation that lists one-time codes: after its upgrade a user sets one up and no passkey, and a later upgrade without it takes the way away" {
    upgrade_with '["CONFIGURE_TOTP"]'
    # the administrator's token lives a minute, the Job takes some
    TOKEN=$(admin_token)
    create_user totp false true
    console_sign_in totp "${PASSWORD}" > /dev/null
    run start_action totp "${PASSWORD}" webauthn-register
    [[ "${output}" == *"kc_action_status=error"* ]]
    run start_action totp "${PASSWORD}" CONFIGURE_TOTP
    [ "${output%% *}" = 200 ]
    secret=$(grep -oE '<input[^>]*name="totpSecret"[^>]*>' "${PAGE}" | grep -oE 'value="[^"]*"' | sed -e 's/^value="//' -e 's/"$//')
    [ -n "${secret}" ]
    run post_form kc-totp-settings-form "totp=$(totp "${secret}")" "totpSecret=${secret}" userLabel=test
    [[ "${output}" == "200 ${CONSOLE}"*"kc_action_status=success"* ]]
    [ "$(api GET "/users/$(user_id totp)/credentials" | jq -c 'map(.type) | sort')" = '["otp","password"]' ]
    # as the README says: the password alone no longer onboards a device
    [ "$(onboard totp "${PASSWORD}")" = null ]
    upgrade_with '[]'
    TOKEN=$(admin_token)
    create_user late false true
    rm -f "${JAR}"
    console_sign_in late "${PASSWORD}" > /dev/null
    run start_action late "${PASSWORD}" CONFIGURE_TOTP
    [[ "${output}" == *"kc_action_status=error"* ]]
    # who has one keeps it
    [ "$(api GET "/users/$(user_id totp)/credentials" | jq -c 'map(.type) | sort')" = '["otp","password"]' ]
}
