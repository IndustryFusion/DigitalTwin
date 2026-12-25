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
# An existing realm brought up to date by the Keycloak chart's post-upgrade Job
# (openspec gh-1414-keycloak-xana-user-management, contracts/platform-identity): this
# removes what the Job adds from the running realm, runs the release's own hook
# Job twice, and checks that everything is back, that the second run changes
# nothing, and that what exists is left as it is. Then it removes, one at a time,
# what a platform installed with an earlier xana lacks (scorpio's Subscriber,
# xana's mqtt-broker audience mapper) and checks that the Job adds it back.
# The realm's security settings (helm/keycloak-realm-security) are put back to
# those of earlier charts (10-year sessions, no events, no brute-force
# protection) before the first run; the Job sets them to the configured values,
# which on the test platform are the ones the realm import created it with.
# The default users, tenant-admin and xana-operator are removed before the first
# run; between the first and the second run an administrator's changes are made
# by hand (a password, an extra role, a missing role, tenant-admin's own password,
# realm_user's Tenant-Admin, a weakened xana-operator): the second run keeps the
# users' changes, adds the missing role and puts xana-operator's settings back.
# The first run warns about tenant-admin's unused one-time password; after
# tenant-admin has set an own password, the second run empties the password of
# its Secret, and the third leaves the Secret as it is. A fifth run meets extra
# roles on the service accounts of xana and xana-user-admin (as a leaked
# user-management secret could give them), both service accounts in groups that
# hold data roles, a disabled service-account user of
# xana, and a deleted tenant-admin with an emptied Secret; a sixth run meets the
# service-account user enabled again and a new one-time password in the Secret
# (what deleting the Secret and upgrading would give). Every run's log must hold
# none of the passwords and client secrets of the Secrets the Job reads.
# teardown_file restores the users and credential-iff-tenant-admin, so that
# later tests find them as installed.
# test-keycloak-xana-operator.bats, which runs after this file, signs operators
# in through the xana-operator this Job recreated and put back.

# shellcheck source=/dev/null  # test/install-diagnostics.bash
. "${BATS_TEST_DIRNAME}/../../install-diagnostics.bash"

NAMESPACE=iff
REALM=iff
RELEASE=keycloak
KEYCLOAK_URL=http://keycloak.local/auth
JOB=keycloak-xana-identity
TEST_JOB=keycloak-xana-identity-test
DESCRIPTION="set by hand in the upgrade test"
DEFAULT_USERS="factory-admin factory-reader kms-deployer-user tenant-admin"
HAND_PASSWORD=Upgrade-test-hand-1
OWN_PASSWORD=Upgrade-test-own-2
REDIRECT_URI=http://xana.local/api/auth/callback
NEW_ONE_TIME_PASSWORD=Upgrade-test-one-time-3
TENANT_SECRET=credential-iff-tenant-admin
TEST_GROUP=upgrade-test-data
HAND_CLIENT=upgrade-test-by-hand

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

api() {  # api <method> <path> [body]: prints the answer; fails on an HTTP error, naming the call
    local args=(-s -X "$1" -H "Authorization: Bearer ${TOKEN}" -w '\n%{http_code}') out code
    [ $# -lt 3 ] || args+=(-H "Content-Type: application/json" -d "$3")
    out=$(curl "${args[@]}" "${KEYCLOAK_URL}/admin/realms/${REALM}$2") || true
    code=${out##*$'\n'}
    if ! [[ "${code}" =~ ^[23][0-9][0-9]$ ]]; then
        echo "api: $1 $2: HTTP ${code:-none}" >&2
        return 22
    fi
    printf '%s' "${out%$'\n'*}"
}

api_status() {  # api_status <method> <path>: prints the HTTP status only
    curl -s -o /dev/null -w '%{http_code}' -X "$1" -H "Authorization: Bearer ${TOKEN}" "${KEYCLOAK_URL}/admin/realms/${REALM}$2"
}

client_uuid() {
    api GET "/clients?clientId=$1" | jq -r '.[0].id // empty'
}

delete_subscriber_role() {  # removes scorpio's Subscriber, and so every mapping of it, if it exists
    local scorpio
    scorpio=$(client_uuid scorpio)
    if curl -sf -o /dev/null -H "Authorization: Bearer ${TOKEN}" \
            "${KEYCLOAK_URL}/admin/realms/${REALM}/clients/${scorpio}/roles/Subscriber"; then
        api DELETE "/clients/${scorpio}/roles/Subscriber"
    fi
}

delete_xana_audience() {  # removes xana's mqtt-broker-audience mapper, if it has one
    local xana mapper
    xana=$(client_uuid xana)
    mapper=$(api GET "/clients/${xana}/protocol-mappers/models" | jq -r '.[] | select(.name == "mqtt-broker-audience") | .id')
    [ -z "${mapper}" ] || api DELETE "/clients/${xana}/protocol-mappers/models/${mapper}"
}

security() {  # the realm's security settings and event listeners, comparable between runs
    jq -n -c \
        --argjson realm "$(api GET "" | jq -c '{ssoSessionIdleTimeout, ssoSessionMaxLifespan, rememberMe,
            offlineSessionIdleTimeout, offlineSessionMaxLifespanEnabled, offlineSessionMaxLifespan,
            bruteForceProtected, permanentLockout, maxTemporaryLockouts, failureFactor, waitIncrementSeconds,
            maxFailureWaitSeconds, maxDeltaTimeSeconds, quickLoginCheckMilliSeconds, minimumQuickLoginWaitSeconds,
            adminEventsExpiration: .attributes.adminEventsExpiration}')" \
        --argjson events "$(api GET /events/config | jq -c '{eventsEnabled, eventsExpiration,
            enabledEventTypes: (.enabledEventTypes | sort), eventsListeners: (.eventsListeners | sort),
            adminEventsEnabled, adminEventsDetailsEnabled}')" \
        '$realm + $events'
}

set_old_security() {  # the settings of earlier charts: 10-year sessions, no events, no brute force
    api PUT "" '{"ssoSessionIdleTimeout":315360000,"ssoSessionMaxLifespan":315360000,"offlineSessionMaxLifespanEnabled":false,"offlineSessionMaxLifespan":5184000,"bruteForceProtected":false,"failureFactor":30,"maxTemporaryLockouts":5,"attributes":{"adminEventsExpiration":"60"}}'
    api PUT /events/config '{"eventsEnabled":false,"adminEventsEnabled":false,"adminEventsDetailsEnabled":false,"enabledEventTypes":[]}'
}

restore_security() {  # restore_security <file from security>: puts the settings back
    api PUT "" "$(jq -c 'del(.eventsEnabled, .eventsExpiration, .enabledEventTypes, .eventsListeners, .adminEventsEnabled, .adminEventsDetailsEnabled)
        | .attributes = {adminEventsExpiration: .adminEventsExpiration} | del(.adminEventsExpiration)' "$1")"
    api PUT /events/config "$(jq -c '{eventsEnabled, eventsExpiration, enabledEventTypes, eventsListeners, adminEventsEnabled, adminEventsDetailsEnabled}' "$1")"
}

realm_user_id() {
    api GET "/users?username=realm_user&exact=true" | jq -r '.[0].id'
}

user_id() {  # user_id <username>: empty when the user does not exist
    api GET "/users?username=$1&exact=true" | jq -r '.[0].id // empty'
}

user_roles() {  # user_roles <username>: its direct realm and client roles, sorted, Keycloak's defaults aside
    api GET "/users/$(user_id "$1")/role-mappings" | jq -c '{
        realm: ([.realmMappings[]?.name] - ["default-roles-iff", "offline_access", "uma_authorization"] | sort),
        clients: (.clientMappings // {} | del(.account) | map_values([.mappings[].name] | sort))}'
}

grant() {  # grant <username> <password>: the answer of a password grant on scorpio
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode client_id=scorpio \
        --data-urlencode "username=$1" --data-urlencode "password=$2"
}

grant_result() {  # grant_result <username> <password>: "ok", or Keycloak's error description
    grant "$1" "$2" | jq -r 'if .access_token then "ok" else .error_description end'
}

set_password() {  # set_password <username> <password> <temporary>
    api PUT "/users/$(user_id "$1")/reset-password" "{\"type\":\"password\",\"value\":\"$2\",\"temporary\":$3}"
}

set_required_actions() {  # set_required_actions <username> <JSON list>: the whole user, as the user profile wants it
    local id
    id=$(user_id "$1")
    api PUT "/users/${id}" "$(api GET "/users/${id}" | jq -c --argjson a "$2" '.requiredActions = $a')"
}

same() {  # same <file> <JSON>: equal, whatever the order of their keys
    [ "$(jq -S -c . "$1")" = "$(jq -S -c . <<<"$2")" ]
}

scope_uuid() {  # scope_uuid <name>: the client scope's id, empty when it does not exist
    api GET /client-scopes | jq -r --arg n "$1" '.[] | select(.name == $n) | .id'
}

clients_without_sub() {  # the clients that issue tokens without the user's id, as a sorted JSON list
    api GET /clients | jq -c '[.[] | select(.protocol == "openid-connect" and (.bearerOnly | not) and .clientId != "realm-management")
        | select((.defaultClientScopes | index("basic") | not)
                 and ([.protocolMappers[]?.protocolMapper] | index("oidc-sub-mapper") | not)) | .clientId] | sort'
}

offline_maxima() {  # the maximum of each client that may issue offline tokens, as a JSON object
    api GET /clients | jq -S -c '[.[] | select((.defaultClientScopes + .optionalClientScopes) | index("offline_access"))
        | {(.clientId): (.attributes["client.offline.session.max.lifespan"] // "realm")}] | add'
}

set_offline_maximum() {  # set_offline_maximum <client> <seconds or empty>
    local uuid
    uuid=$(client_uuid "$1")
    api PUT "/clients/${uuid}" "$(api GET "/clients/${uuid}" | jq -c --arg v "$2" '.attributes["client.offline.session.max.lifespan"] = $v')"
}

token_names_user() {  # token_names_user <public client>: "yes" when realm_user's access token has its id as sub
    curl -s -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
        --data-urlencode grant_type=password --data-urlencode "client_id=$1" --data-urlencode username=realm_user \
        --data-urlencode "password=$(secret_value credential-iff-realm-user-iff password)" \
        | jq -r --arg id "$(realm_user_id)" '.access_token | split(".")[1] | gsub("-"; "+") | gsub("_"; "/") | @base64d | fromjson
            | if .sub == $id then "yes" else "no" end'
}

ACCOUNT_ACTIONS="CONFIGURE_TOTP CONFIGURE_RECOVERY_AUTHN_CODES webauthn-register webauthn-register-passwordless delete_credential idp_link"

# account_defaults: what users may do with their own account as Keycloak makes it, in a realm of
# an earlier chart, with an attribute of the installation that users may edit
account_defaults() {
    local account console role s a
    account=$(client_uuid account)
    console=$(client_uuid account-console)
    api PUT /users/profile "$(api GET /users/profile | jq -c '.attributes |= (map(select(.name != "upgrade-test-shift"))
        | map(.permissions.edit = ["admin", "user"])
        + [{name: "upgrade-test-shift", permissions: {view: ["admin", "user"], edit: ["admin", "user"]}}])')" > /dev/null
    role=$(api GET "/clients/${account}/roles/manage-account")
    api POST "/roles/default-roles-${REALM}/composites" "[${role}]"
    api POST "/clients/${console}/scope-mappings/clients/${account}" "[${role}]"
    for s in roles profile; do api DELETE "/clients/${console}/default-client-scopes/$(scope_uuid "${s}")"; done
    for s in $(api GET "/clients/${console}/protocol-mappers/models" | jq -r '.[] | select(.name == "view-profile") | .id'); do
        api DELETE "/clients/${console}/protocol-mappers/models/${s}"
    done
    for a in ${ACCOUNT_ACTIONS}; do
        # A realm that began with an earlier Keycloak may lack an action (one imported by
        # v0.10 has no CONFIGURE_RECOVERY_AUTHN_CODES): registered as the Job registers one
        # it wants, so that every action exists and starts enabled, and the Job turns each off.
        if [ "$(api_status GET "/authentication/required-actions/${a}")" = 404 ]; then
            api POST /authentication/register-required-action "{\"providerId\":\"${a}\",\"name\":\"${a}\"}" > /dev/null
        fi
        api PUT "/authentication/required-actions/${a}" "$(api GET "/authentication/required-actions/${a}" | jq -c '.enabled = true')"
    done
}

account_state() {  # what users may do with their own account, comparable between runs
    local account console
    account=$(client_uuid account)
    console=$(client_uuid account-console)
    jq -n -S -c --argjson edit "$(api GET /users/profile | jq -c '[.attributes[] | {(.name): .permissions.edit}] | add')" \
        --argjson scopes "$(api GET "/clients/${console}/default-client-scopes" | jq -c 'map(.name) | sort')" \
        --argjson carries "$(api GET "/clients/${console}/scope-mappings/clients/${account}" | jq -c 'map(.name) | sort')" \
        --argjson gives "$(api GET "/clients/${console}/protocol-mappers/models" | jq -c '[.[] | select(.protocolMapper == "oidc-hardcoded-role-mapper") | .config.role]')" \
        --argjson default "$(api GET "/roles/default-roles-${REALM}/composites/clients/${account}" | jq -c 'map(.name) | sort')" \
        --argjson on "$(api GET /authentication/required-actions | jq -c --arg a "${ACCOUNT_ACTIONS}" '[.[] | select(.enabled) | .alias] | map(select(. as $x | $a | split(" ") | index($x))) | sort')" \
        '{$edit, $scopes, $carries, $gives, $default, $on}'
}

operator_uuid() {
    client_uuid "$(secret_value keycloak-client-secret-xana-operator CLIENT_ID)"
}

operator_state() {  # xana-operator's security settings, scopes, role scope and secret
    local uuid
    uuid=$(operator_uuid)
    jq -n \
        --argjson client "$(api GET "/clients/${uuid}" | jq -c '{publicClient, standardFlowEnabled, implicitFlowEnabled,
            directAccessGrantsEnabled, serviceAccountsEnabled, fullScopeAllowed, redirectUris, webOrigins,
            pkce: .attributes["pkce.code.challenge.method"], loginTheme: .attributes.login_theme}')" \
        --argjson defaultScopes "$(api GET "/clients/${uuid}/default-client-scopes" | jq -c 'map(.name) | sort')" \
        --argjson optionalScopes "$(api GET "/clients/${uuid}/optional-client-scopes" | jq -c 'map(.name) | sort')" \
        --argjson realmScope "$(api GET "/clients/${uuid}/scope-mappings/realm" | jq -c 'map(.name) | sort')" \
        --argjson scorpioScope "$(api GET "/clients/${uuid}/scope-mappings/clients/$(client_uuid scorpio)" | jq -c 'map(.name) | sort')" \
        --argjson fusekiScope "$(api GET "/clients/${uuid}/scope-mappings/clients/$(client_uuid fuseki)" | jq -c 'map(.name) | sort')" \
        --argjson secret "$(api GET "/clients/${uuid}/client-secret" | jq -c .value)" \
        --argjson mappers "$(api GET "/clients/${uuid}/protocol-mappers/models" | jq -c 'map({name, protocolMapper, config}) | sort_by(.name)')" \
        '{$client, $defaultScopes, $optionalScopes, $realmScope, $scorpioScope, $fusekiScope, $secret, $mappers}'
}

users_state() {  # users_state <dir> <suffix>: each default user's roles and required actions, and realm_user's roles
    local u
    for u in ${DEFAULT_USERS}; do
        user_roles "${u}" > "$1/roles-${u}-$2"
        api GET "/users/$(user_id "${u}")" | jq -c '.requiredActions | sort' > "$1/actions-${u}-$2"
    done
    user_roles realm_user > "$1/roles-realm_user-$2"
}

weaken_operator() {  # what a careless administrator might do to xana-operator
    local uuid offline
    uuid=$(operator_uuid)
    api PUT "/clients/${uuid}" "$(api GET "/clients/${uuid}" | jq -c '.directAccessGrantsEnabled = true
        | .fullScopeAllowed = true | .redirectUris = ["*"] | .webOrigins = ["*"] | .attributes["pkce.code.challenge.method"] = ""
        | .attributes.login_theme = "keycloak"')"
    offline=$(api GET /client-scopes | jq -r '.[] | select(.name == "offline_access") | .id')
    api PUT "/clients/${uuid}/default-client-scopes/${offline}"
    # roles its tokens must not carry, a mapper of its own and a sub mapper that puts the id
    # into no access token
    api POST "/clients/${uuid}/scope-mappings/realm" "[$(api GET /roles/offline_access)]"
    scorpio=$(client_uuid scorpio)
    api POST "/clients/${uuid}/scope-mappings/clients/${scorpio}" "[$(api GET "/clients/${scorpio}/roles/Factory-Writer")]"
    api POST "/clients/${uuid}/protocol-mappers/models" '{"name":"hand-made","protocol":"openid-connect","protocolMapper":"oidc-usermodel-attribute-mapper","config":{"user.attribute":"IF_COMPANY","claim.name":"IF_COMPANY","access.token.claim":"true"}}'
    sub=$(api GET "/clients/${uuid}/protocol-mappers/models" | jq -c '.[] | select(.name == "sub") | .config["access.token.claim"] = "false"')
    api PUT "/clients/${uuid}/protocol-mappers/models/$(jq -r .id <<<"${sub}")" "${sub}"
}

run_hook_job() {  # run_hook_job <log file>: runs the release's hook Job once, under another name, waits for it and keeps its log
    kubectl -n "${NAMESPACE}" delete job "${TEST_JOB}" --ignore-not-found --wait
    helm -n "${NAMESPACE}" get hooks "${RELEASE}" \
        | yq "select(.kind == \"Job\" and .metadata.name == \"${JOB}\")
              | .metadata.name = \"${TEST_JOB}\" | del(.metadata.annotations)" \
        | kubectl -n "${NAMESPACE}" apply -f -
    # The Job's own log holds no credential (every run's log is checked below), so
    # it is printed with its state when the Job does not complete (#1621).
    if ! kubectl -n "${NAMESPACE}" wait --for=condition=complete "job/${TEST_JOB}" --timeout=600s; then
        job_failure_diagnostics "${NAMESPACE}" "${TEST_JOB}" >&2
        return 1
    fi
    # both containers: kcadm's lines, then tenant-admin-secret's
    kubectl -n "${NAMESPACE}" logs "job/${TEST_JOB}" --all-containers > "$1"
}

tenant_secret() {  # the data of credential-iff-tenant-admin, comparable between runs
    kubectl -n "${NAMESPACE}" get "secret/${TENANT_SECRET}" -o json | jq -S -c '.data'
}

set_tenant_secret() {  # set_tenant_secret <JSON merge of .data>: changes credential-iff-tenant-admin's data
    kubectl -n "${NAMESPACE}" patch "secret/${TENANT_SECRET}" --type merge -p "{\"data\": $1}"
}

sa_id() {  # sa_id <clientId>: the id of its service-account user
    api GET "/users?username=service-account-$1&exact=true" | jq -r '.[0].id'
}

sa_roles() {  # sa_roles <clientId>: its service account's realm and client roles, sorted
    api GET "/users/$(sa_id "$1")/role-mappings" | jq -c '{realm: ([.realmMappings[]?.name] | sort),
        clients: (.clientMappings // {} | map_values([.mappings[].name] | sort))}'
}

give_role() {  # give_role <user id> <client|realm> <role>
    if [ "$2" = realm ]; then
        api POST "/users/$1/role-mappings/realm" "[$(api GET "/roles/$3")]"
    else
        local c
        c=$(client_uuid "$2")
        api POST "/users/$1/role-mappings/clients/${c}" "[$(api GET "/clients/${c}/roles/$3")]"
    fi
}

group_id() {  # group_id <name>: the id of the top-level group, empty when it does not exist
    api GET "/groups?search=$1&exact=true" | jq -r --arg n "$1" '.[] | select(.name == $n) | .id'
}

sa_effective() {  # sa_effective <clientId>: its service account's groups and effective realm and scorpio roles, sorted
    local id
    id=$(sa_id "$1")
    jq -n -c --argjson groups "$(api GET "/users/${id}/groups" | jq -c 'map(.path) | sort')" \
        --argjson realm "$(api GET "/users/${id}/role-mappings/realm/composite" | jq -c 'map(.name) | sort')" \
        --argjson scorpio "$(api GET "/users/${id}/role-mappings/clients/$(client_uuid scorpio)/composite" | jq -c 'map(.name) | sort')" \
        '{$groups, $realm, $scorpio}'
}

set_enabled() {  # set_enabled <user id> <true|false>
    api PUT "/users/$1" "$(api GET "/users/$1" | jq -c --argjson e "$2" '.enabled = $e')"
}

secret_values() {  # the passwords and client secrets of the Secrets the Job reads, one per line
    local s
    secret_value keycloak-initial-admin password
    echo
    for s in xana xana-user-admin xana-operator; do
        secret_value "keycloak-client-secret-${s}" CLIENT_SECRET
        echo
    done
    for s in factory-admin factory-reader kms-deployer-user; do
        secret_value "credential-iff-${s}" password
        echo
    done
    jq -r '.password | @base64d' "${BATS_FILE_TMPDIR}/tenant-secret-original"
}

state() {  # what the Job is responsible for, comparable between runs
    local xana uadmin
    xana=$(client_uuid xana)
    uadmin=$(client_uuid xana-user-admin)
    jq -n \
        --argjson roles "$(api GET /roles | jq -c '[.[] | select(.name == "kms-admin" or .name == "Tenant-Admin") | {name, id, description}] | sort_by(.name)')" \
        --argjson realmUser "$(api GET "/users/$(realm_user_id)/role-mappings/realm" | jq -c '[.[].name] | sort')" \
        --argjson subscriber "$(api GET "/clients/$(client_uuid scorpio)/roles/Subscriber" | jq -c '{name, description}')" \
        --argjson clients "$(jq -n --arg a "${xana}" --arg b "${uadmin}" '[$a, $b]')" \
        --argjson xanaClient "$(api GET "/clients/${xana}" | jq -c 'del(.protocolMappers)')" \
        --argjson xanaSecret "$(api GET "/clients/${xana}/client-secret" | jq -c .value)" \
        --argjson xanaMappers "$(api GET "/clients/${xana}/protocol-mappers/models" | jq -c 'map(del(.id)) | sort_by(.name)')" \
        --argjson xanaRoles "$(api GET "/users/$(api GET "/clients/${xana}/service-account-user" | jq -r .id)/role-mappings" | jq -c '.clientMappings | map_values([.mappings[].name] | sort)')" \
        --argjson adminRoles "$(api GET "/users/$(api GET "/clients/${uadmin}/service-account-user" | jq -r .id)/role-mappings" | jq -c '.clientMappings | map_values([.mappings[].name] | sort)')" \
        --argjson security "$(security)" \
        '{$roles, $realmUser, $subscriber, $clients, $xanaClient, $xanaSecret, $xanaMappers, $xanaRoles, $adminRoles, $security}'
}

setup_file() {
    TOKEN=$(admin_token)
    export TOKEN
    # credential-iff-tenant-admin as installed, which teardown_file restores
    tenant_secret > "${BATS_FILE_TMPDIR}/tenant-secret-original"
    # whether realm_user was a Tenant-Admin before, which teardown_file restores
    api GET "/users/$(realm_user_id)/role-mappings/realm" | jq -r 'map(.name) | index("Tenant-Admin") != null' \
        > "${BATS_FILE_TMPDIR}/realm-user-tenant-admin"
    # what the Job adds, removed from the running realm; teardown_file runs the Job again
    # if setup_file stops before the Job's first run, so the files after this one find the
    # realm as the Job leaves it
    touch "${BATS_FILE_TMPDIR}/stripped"
    for c in xana xana-user-admin "$(secret_value keycloak-client-secret-xana-operator CLIENT_ID)"; do
        uuid=$(client_uuid "${c}")
        [ -z "${uuid}" ] || api DELETE "/clients/${uuid}"
    done
    for u in ${DEFAULT_USERS}; do
        id=$(user_id "${u}")
        [ -z "${id}" ] || api DELETE "/users/${id}"
    done
    tenant=$(api GET /roles/Tenant-Admin)
    api DELETE "/users/$(realm_user_id)/role-mappings/realm" "[${tenant}]"
    api DELETE /roles-by-id/"$(jq -r .id <<<"${tenant}")"
    api DELETE /roles-by-id/"$(api GET /roles/kms-admin | jq -r .id)"
    delete_subscriber_role
    # a realm imported before Keycloak 25 has no client scope basic; and a client made by hand
    api DELETE "/client-scopes/$(scope_uuid basic)"
    api POST /clients "{\"clientId\":\"${HAND_CLIENT}\",\"publicClient\":true,\"directAccessGrantsEnabled\":true,\"optionalClientScopes\":[\"offline_access\"]}"
    set_offline_maximum scorpio ""
    clients_without_sub > "${BATS_FILE_TMPDIR}/without-sub-before"
    account_defaults
    account_state > "${BATS_FILE_TMPDIR}/account-before"
    # the security settings as the realm import created them, then those of earlier charts
    security > "${BATS_FILE_TMPDIR}/security-configured"
    set_old_security
    security > "${BATS_FILE_TMPDIR}/security-old"

    run_hook_job "${BATS_FILE_TMPDIR}/log-first"
    TOKEN=$(admin_token)
    tenant_secret > "${BATS_FILE_TMPDIR}/tenant-secret-first"
    state > "${BATS_FILE_TMPDIR}/first"
    users_state "${BATS_FILE_TMPDIR}" first
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        grant_result "${u}" "$(secret_value "credential-iff-${u}" password)" > "${BATS_FILE_TMPDIR}/grant-${u}-first"
    done
    operator_state > "${BATS_FILE_TMPDIR}/operator-first"
    clients_without_sub > "${BATS_FILE_TMPDIR}/without-sub-first"
    account_state > "${BATS_FILE_TMPDIR}/account-first"
    offline_maxima > "${BATS_FILE_TMPDIR}/offline-maxima-first"
    token_names_user "${HAND_CLIENT}" > "${BATS_FILE_TMPDIR}/hand-client-sub"
    # changes by hand that the next run must keep
    role=$(api GET /roles/kms-admin | jq -c --arg d "${DESCRIPTION}" '.description = $d')
    api PUT /roles/kms-admin "${role}"
    set_password factory-reader "${HAND_PASSWORD}" false
    scorpio=$(client_uuid scorpio)
    api POST "/users/$(user_id factory-reader)/role-mappings/clients/${scorpio}" "[$(api GET "/clients/${scorpio}/roles/Subscriber")]"
    set_password tenant-admin "${OWN_PASSWORD}" false
    set_required_actions tenant-admin '[]'
    api POST "/users/$(realm_user_id)/role-mappings/realm" "[$(api GET /roles/Tenant-Admin)]"
    # a change by hand that the next run must undo: a missing role, a weakened operator client
    fuseki=$(client_uuid fuseki)
    api DELETE "/users/$(user_id factory-admin)/role-mappings/clients/${fuseki}" "[$(api GET "/clients/${fuseki}/roles/Factory-Admin")]"
    weaken_operator
    operator_state > "${BATS_FILE_TMPDIR}/operator-weakened"
    jq --arg d "${DESCRIPTION}" '(.roles[] | select(.name == "kms-admin")).description = $d
        | .realmUser = (.realmUser + ["Tenant-Admin"] | unique)' \
        "${BATS_FILE_TMPDIR}/first" > "${BATS_FILE_TMPDIR}/expected"
    run_hook_job "${BATS_FILE_TMPDIR}/log-second"
    TOKEN=$(admin_token)
    tenant_secret > "${BATS_FILE_TMPDIR}/tenant-secret-second"
    state > "${BATS_FILE_TMPDIR}/second"
    users_state "${BATS_FILE_TMPDIR}" second
    grant_result factory-reader "${HAND_PASSWORD}" > "${BATS_FILE_TMPDIR}/grant-factory-reader-second"
    grant_result tenant-admin "${OWN_PASSWORD}" > "${BATS_FILE_TMPDIR}/grant-tenant-admin-second"
    operator_state > "${BATS_FILE_TMPDIR}/operator-second"
    account_state > "${BATS_FILE_TMPDIR}/account-second"
    # a platform installed with the earlier xana: the client exists, scorpio has no Subscriber
    delete_subscriber_role
    run_hook_job "${BATS_FILE_TMPDIR}/log-third"
    TOKEN=$(admin_token)
    tenant_secret > "${BATS_FILE_TMPDIR}/tenant-secret-third"
    state > "${BATS_FILE_TMPDIR}/third"
    # a platform installed with the earlier xana: the client exists without the MQTT audience
    delete_xana_audience
    state > "${BATS_FILE_TMPDIR}/without-audience"
    run_hook_job "${BATS_FILE_TMPDIR}/log-fourth"
    TOKEN=$(admin_token)
    state > "${BATS_FILE_TMPDIR}/fourth"
    # what a leaked xana-user-admin secret could do: extra roles on both service accounts,
    # xana's service-account user disabled; and tenant-admin deleted with its Secret emptied
    uadmin=$(sa_id xana-user-admin)
    give_role "${uadmin}" scorpio Factory-Admin
    give_role "${uadmin}" fuseki Factory-Reader
    give_role "${uadmin}" realm Tenant-Admin
    give_role "${uadmin}" realm-management query-clients
    xana=$(sa_id xana)
    give_role "${xana}" scorpio Factory-Admin
    give_role "${xana}" realm-management manage-users
    # a group with scorpio's Factory-Admin and Tenant-Admin, and a subgroup of it: xana's
    # service account in the group, xana-user-admin's in the subgroup
    api POST /groups "{\"name\": \"${TEST_GROUP}\"}"
    group=$(group_id "${TEST_GROUP}")
    api POST "/groups/${group}/children" '{"name": "readers"}'
    subgroup=$(api GET "/groups/${group}/children" | jq -r '.[] | select(.name == "readers") | .id')
    scorpio=$(client_uuid scorpio)
    api POST "/groups/${group}/role-mappings/clients/${scorpio}" "[$(api GET "/clients/${scorpio}/roles/Factory-Admin")]"
    api POST "/groups/${group}/role-mappings/realm" "[$(api GET /roles/Tenant-Admin)]"
    api PUT "/users/${xana}/groups/${group}"
    api PUT "/users/${uadmin}/groups/${subgroup}"
    touch "${BATS_FILE_TMPDIR}/extras-given"
    sa_effective xana-user-admin > "${BATS_FILE_TMPDIR}/uadmin-effective-extras"
    sa_effective xana > "${BATS_FILE_TMPDIR}/xana-effective-extras"
    sa_roles xana-user-admin > "${BATS_FILE_TMPDIR}/uadmin-roles-extras"
    sa_roles xana > "${BATS_FILE_TMPDIR}/xana-roles-extras"
    set_enabled "${xana}" false
    api DELETE "/users/$(user_id tenant-admin)"
    run_hook_job "${BATS_FILE_TMPDIR}/log-fifth"
    TOKEN=$(admin_token)
    sa_roles xana-user-admin > "${BATS_FILE_TMPDIR}/uadmin-roles-fifth"
    sa_roles xana > "${BATS_FILE_TMPDIR}/xana-roles-fifth"
    sa_effective xana-user-admin > "${BATS_FILE_TMPDIR}/uadmin-effective-fifth"
    sa_effective xana > "${BATS_FILE_TMPDIR}/xana-effective-fifth"
    api GET "/users/$(sa_id xana)" | jq -r .enabled > "${BATS_FILE_TMPDIR}/xana-enabled-fifth"
    user_id tenant-admin > "${BATS_FILE_TMPDIR}/tenant-admin-fifth"
    # xana's service-account user enabled again, and a new one-time password in the Secret,
    # as deleting the Secret and upgrading gives (the Secret is patched, not deleted, so
    # that helm keeps owning it)
    set_enabled "$(sa_id xana)" true
    set_tenant_secret "{\"password\": \"$(printf '%s' "${NEW_ONE_TIME_PASSWORD}" | base64)\", \"status\": null}"
    run_hook_job "${BATS_FILE_TMPDIR}/log-sixth"
    TOKEN=$(admin_token)
    sa_roles xana-user-admin > "${BATS_FILE_TMPDIR}/uadmin-roles-sixth"
    sa_roles xana > "${BATS_FILE_TMPDIR}/xana-roles-sixth"
    api GET "/users/$(user_id tenant-admin)" | jq -c '.requiredActions' > "${BATS_FILE_TMPDIR}/tenant-admin-actions-sixth"
    grant_result tenant-admin "${NEW_ONE_TIME_PASSWORD}" > "${BATS_FILE_TMPDIR}/grant-tenant-admin-sixth"
    tenant_secret > "${BATS_FILE_TMPDIR}/tenant-secret-sixth"
}

teardown_file() {
    TOKEN=$(admin_token)
    # a setup that stopped after stripping the realm and before the Job's first run: the Job
    # puts back what it adds
    if [ -e "${BATS_FILE_TMPDIR}/stripped" ] && [ ! -s "${BATS_FILE_TMPDIR}/log-first" ]; then
        echo "# setup_file stopped before the Job ran: running it to restore the realm" >&3
        run_hook_job "${BATS_FILE_TMPDIR}/log-restore" || true
        TOKEN=$(admin_token)
    fi
    # a failed setup must not leave the service accounts with extra roles or disabled
    if [ -e "${BATS_FILE_TMPDIR}/extras-given" ] && [ ! -s "${BATS_FILE_TMPDIR}/log-sixth" ]; then
        set_enabled "$(sa_id xana)" true || true
        run_hook_job "${BATS_FILE_TMPDIR}/log-teardown" || true
        TOKEN=$(admin_token)
    fi
    kubectl -n "${NAMESPACE}" delete job "${TEST_JOB}" --ignore-not-found
    api PUT /users/profile "$(api GET /users/profile | jq -c '.attributes |= map(select(.name != "upgrade-test-shift"))')" > /dev/null || true
    hand=$(client_uuid "${HAND_CLIENT}" || true)
    [ -z "${hand}" ] || api DELETE "/clients/${hand}" || true
    group=$(group_id "${TEST_GROUP}" || true)
    [ -z "${group}" ] || api DELETE "/groups/${group}" || true
    # credential-iff-tenant-admin as installed: its password, no status
    if [ -s "${BATS_FILE_TMPDIR}/tenant-secret-original" ]; then
        set_tenant_secret "$(jq -c '. + {status: null}' "${BATS_FILE_TMPDIR}/tenant-secret-original")" || true
        if [ -z "$(user_id tenant-admin)" ]; then
            api POST /users '{"username":"tenant-admin","enabled":true,"firstName":"Tenant","lastName":"Admin","email":"tenant-admin@example.com","emailVerified":true}' || true
            give_role "$(user_id tenant-admin)" realm Tenant-Admin || true
        fi
    fi
    # the users as installed: the passwords of their Secrets, tenant-admin's one-time
    if [ -n "$(user_id factory-reader)" ]; then
        set_password factory-reader "$(secret_value credential-iff-factory-reader password)" false || true
        scorpio=$(client_uuid scorpio)
        api DELETE "/users/$(user_id factory-reader)/role-mappings/clients/${scorpio}" \
            "[$(api GET "/clients/${scorpio}/roles/Subscriber")]" || true
    fi
    if [ -n "$(user_id tenant-admin)" ]; then
        set_password tenant-admin "$(secret_value credential-iff-tenant-admin password)" true || true
        set_required_actions tenant-admin '["UPDATE_PASSWORD"]' || true
    fi
    if [ "$(cat "${BATS_FILE_TMPDIR}/realm-user-tenant-admin" 2>/dev/null)" = false ]; then
        api DELETE "/users/$(realm_user_id)/role-mappings/realm" "[$(api GET /roles/Tenant-Admin)]" || true
    fi
    # a failed run must not leave the realm with the old security settings
    if [ -s "${BATS_FILE_TMPDIR}/security-configured" ]; then
        TOKEN=$(admin_token)
        restore_security "${BATS_FILE_TMPDIR}/security-configured"
    fi
}

setup() {
    TOKEN=$(admin_token)
}

@test "the Job adds the missing realm roles" {
    [ "$(jq -c '[.roles[].name]' "${BATS_FILE_TMPDIR}/first")" = '["Tenant-Admin","kms-admin"]' ]
}

@test "the Job does not give realm_user Tenant-Admin, and keeps it where realm_user holds it" {
    # the role was deleted and recreated before the first run, so realm_user lacked it
    run jq -e '.realmUser | index("Tenant-Admin")' "${BATS_FILE_TMPDIR}/first"
    [ "${status}" -ne 0 ]
    # given by hand before the second run, as on a platform installed with the earlier chart
    jq -e '.realm | index("Tenant-Admin")' "${BATS_FILE_TMPDIR}/roles-realm_user-second" > /dev/null
}

@test "the Job adds both clients, and their Secrets' credentials work" {
    jq -e '.clients | all(. != "")' "${BATS_FILE_TMPDIR}/first" > /dev/null
    for c in xana xana-user-admin; do
        curl -sf -o /dev/null -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
            --data-urlencode grant_type=client_credentials \
            --data-urlencode "client_id=$(secret_value "keycloak-client-secret-${c}" CLIENT_ID)" \
            --data-urlencode "client_secret=$(secret_value "keycloak-client-secret-${c}" CLIENT_SECRET)"
    done
}

@test "the Job adds scorpio's role Subscriber, with its description" {
    [ "$(jq -r .subscriber.name "${BATS_FILE_TMPDIR}/first")" = Subscriber ]
    [ -n "$(jq -r '.subscriber.description // empty' "${BATS_FILE_TMPDIR}/first")" ]
}

@test "the service accounts get exactly their roles" {
    [ "$(jq -c '.xanaRoles | with_entries(select(.key != "account"))' "${BATS_FILE_TMPDIR}/first")" \
        = '{"scorpio":["Factory-Reader","Subscriber"]}' ]
    [ "$(jq -c '.adminRoles | with_entries(select(.key != "account"))' "${BATS_FILE_TMPDIR}/first")" \
        = '{"realm-management":["manage-users"]}' ]
}

@test "a second run changes nothing and keeps a description set by hand" {
    [ "$(jq -S . "${BATS_FILE_TMPDIR}/second")" = "$(jq -S . "${BATS_FILE_TMPDIR}/expected")" ]
}

@test "the factory roles on scorpio and fuseki are still there" {
    for c in scorpio fuseki; do
        uuid=$(client_uuid "${c}")
        for role in Factory-Admin Factory-Reader; do
            api GET "/clients/${uuid}/roles/${role}" > /dev/null
        done
    done
}

@test "an existing xana without Subscriber gets it, and nothing else changes" {
    [ "$(jq -c '.xanaRoles.scorpio' "${BATS_FILE_TMPDIR}/third")" = '["Factory-Reader","Subscriber"]' ]
    [ "$(jq -S . "${BATS_FILE_TMPDIR}/third")" = "$(jq -S . "${BATS_FILE_TMPDIR}/expected")" ]
}

@test "the Job gives a xana it creates the mqtt-broker audience mapper" {
    jq -e '[.xanaMappers[] | select(.name == "mqtt-broker-audience")] | length == 1 and (.[0]
            | .protocolMapper == "oidc-audience-mapper"
              and .config["included.client.audience"] == "mqtt-broker"
              and .config["access.token.claim"] == "true"
              and .config["id.token.claim"] == "false")' "${BATS_FILE_TMPDIR}/first" > /dev/null
}

@test "an existing xana without the audience mapper gets it back, and nothing else changes" {
    jq -e '[.xanaMappers[] | select(.name == "mqtt-broker-audience")] | length == 0' \
        "${BATS_FILE_TMPDIR}/without-audience" > /dev/null
    [ "$(jq -S . "${BATS_FILE_TMPDIR}/fourth")" = "$(jq -S . "${BATS_FILE_TMPDIR}/expected")" ]
    token=$(curl -sf -X POST "${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect/token" \
            --data-urlencode grant_type=client_credentials \
            --data-urlencode "client_id=$(secret_value keycloak-client-secret-xana CLIENT_ID)" \
            --data-urlencode "client_secret=$(secret_value keycloak-client-secret-xana CLIENT_SECRET)" \
        | jq -r .access_token)
    payload=$(cut -d. -f2 <<<"${token}" | tr '_-' '/+')
    while [ $(( ${#payload} % 4 )) -ne 0 ]; do payload="${payload}="; done
    base64 -d <<<"${payload}" 2>/dev/null \
        | jq -e '.aud | if type == "array" then . else [.] end | index("mqtt-broker")' > /dev/null
}

@test "the Job sets the configured security settings on a realm with those of earlier charts" {
    # the old settings were in place before the run
    jq -e '.ssoSessionIdleTimeout == 315360000 and .bruteForceProtected == false and .eventsEnabled == false' \
        "${BATS_FILE_TMPDIR}/security-old" > /dev/null
    [ "$(jq -S .security "${BATS_FILE_TMPDIR}/first")" = "$(jq -S . "${BATS_FILE_TMPDIR}/security-configured")" ]
}

@test "the Job keeps the realm's event listeners" {
    [ "$(jq -c .security.eventsListeners "${BATS_FILE_TMPDIR}/first")" \
        = "$(jq -c .eventsListeners "${BATS_FILE_TMPDIR}/security-old")" ]
}

@test "the Job adds the default users and tenant-admin with their roles" {
    for u in factory-admin factory-reader; do
        role=$([ "${u}" = factory-admin ] && echo Factory-Admin || echo Factory-Reader)
        same "${BATS_FILE_TMPDIR}/roles-${u}-first" "{\"realm\":[],\"clients\":{\"fuseki\":[\"${role}\"],\"scorpio\":[\"${role}\"]}}"
    done
    same "${BATS_FILE_TMPDIR}/roles-kms-deployer-user-first" '{"realm":["kms-admin"],"clients":{}}'
    same "${BATS_FILE_TMPDIR}/roles-tenant-admin-first" '{"realm":["Tenant-Admin"],"clients":{}}'
}

@test "the default users the Job adds sign in with the passwords of their Secrets" {
    for u in factory-admin factory-reader kms-deployer-user; do
        [ "$(cat "${BATS_FILE_TMPDIR}/grant-${u}-first")" = ok ]
        [ "$(cat "${BATS_FILE_TMPDIR}/actions-${u}-first")" = '[]' ]
    done
}

@test "the tenant-admin the Job adds has the one-time password of its Secret" {
    [ "$(cat "${BATS_FILE_TMPDIR}/actions-tenant-admin-first")" = '["UPDATE_PASSWORD"]' ]
    # "not fully set up", not "invalid credentials": the password is the Secret's
    [[ "$(cat "${BATS_FILE_TMPDIR}/grant-tenant-admin-first")" == *"not fully set up"* ]]
}

@test "a second run keeps a changed password and an extra role" {
    [ "$(cat "${BATS_FILE_TMPDIR}/grant-factory-reader-second")" = ok ]
    jq -e '.clients.scorpio | index("Subscriber") and index("Factory-Reader")' \
        "${BATS_FILE_TMPDIR}/roles-factory-reader-second" > /dev/null
}

@test "a second run keeps tenant-admin's own password and gives it no required action" {
    [ "$(cat "${BATS_FILE_TMPDIR}/grant-tenant-admin-second")" = ok ]
    [ "$(cat "${BATS_FILE_TMPDIR}/actions-tenant-admin-second")" = '[]' ]
}

@test "a second run gives back a missing role" {
    same "${BATS_FILE_TMPDIR}/roles-factory-admin-second" '{"realm":[],"clients":{"fuseki":["Factory-Admin"],"scorpio":["Factory-Admin"]}}'
}

@test "the Job adds xana-operator with its security settings, role scope and the secret of its Secret" {
    f="${BATS_FILE_TMPDIR}/operator-first"
    jq -c .client "${f}" > "${BATS_TEST_TMPDIR}/client"
    same "${BATS_TEST_TMPDIR}/client" "{\"publicClient\":false,\"standardFlowEnabled\":true,\"implicitFlowEnabled\":false,\"directAccessGrantsEnabled\":false,\"serviceAccountsEnabled\":false,\"fullScopeAllowed\":false,\"redirectUris\":[\"${REDIRECT_URI}\"],\"webOrigins\":[],\"pkce\":\"S256\",\"loginTheme\":\"xana\"}"
    run jq -e '(.defaultScopes + .optionalScopes) | index("offline_access")' "${f}"
    [ "${status}" -ne 0 ]
    jq -e '.defaultScopes | index("roles") and index("profile") and index("email") and index("pgrest_role")' "${f}" > /dev/null
    [ "$(jq -c '[.realmScope, .scorpioScope, .fusekiScope]' "${f}")" \
        = '[["Tenant-Admin","kms-admin"],["Factory-Admin","Factory-Reader","Subscriber"],["Factory-Admin","Factory-Reader"]]' ]
    [ "$(jq -r .secret "${f}")" = "$(secret_value keycloak-client-secret-xana-operator CLIENT_SECRET)" ]
}

@test "a second run puts a weakened xana-operator back and keeps its secret" {
    # the weakening took effect, also of the login theme, the role scope and the mappers
    jq -e '.client.directAccessGrantsEnabled and (.defaultScopes | index("offline_access"))
           and .client.loginTheme == "keycloak" and (.realmScope | index("offline_access"))
           and (.scorpioScope | index("Factory-Writer")) and ([.mappers[].name] | index("hand-made"))
           and (.mappers[] | select(.name == "sub") | .config["access.token.claim"] == "false")' \
        "${BATS_FILE_TMPDIR}/operator-weakened" > /dev/null
    [ "$(jq -S . "${BATS_FILE_TMPDIR}/operator-second")" = "$(jq -S . "${BATS_FILE_TMPDIR}/operator-first")" ]
}

@test "a second run removes xana-operator's extra role scope and mapper and names each" {
    grep -qx "client xana-operator: scope realm offline_access removed, its tokens must not carry it" "${BATS_FILE_TMPDIR}/log-second"
    grep -qx "client xana-operator: scope scorpio Factory-Writer removed, its tokens must not carry it" "${BATS_FILE_TMPDIR}/log-second"
    grep -qx "client xana-operator: mapper hand-made removed, it is not a configured one" "${BATS_FILE_TMPDIR}/log-second"
    grep -qx "client xana-operator: mapper sub present, set to the configured one" "${BATS_FILE_TMPDIR}/log-second"
    # and the first run, on the client it created, removed nothing
    run grep -q 'removed, its tokens must not carry it\|removed, it is not a configured one' "${BATS_FILE_TMPDIR}/log-first"
    [ "${status}" -ne 0 ]
}

@test "the Job's log names each user it adds with the Secret its password comes from" {
    for u in factory-admin factory-reader kms-deployer-user; do
        grep -qx "user ${u}: added with the password of Secret credential-iff-${u}" "${BATS_FILE_TMPDIR}/log-first"
    done
    grep -qx "user tenant-admin: added with the password of Secret credential-iff-tenant-admin (one-time: Keycloak asks for a new one at the first sign-in)" \
        "${BATS_FILE_TMPDIR}/log-first"
    grep -qx "user factory-reader: holds its roles" "${BATS_FILE_TMPDIR}/log-first"
}

@test "the Job's log says that the Secret's password may not apply to a user that exists" {
    # factory-reader's password was changed by hand before the second run
    grep -qx "user factory-reader: exists, password not changed; the password in Secret credential-iff-factory-reader may not apply to it" \
        "${BATS_FILE_TMPDIR}/log-second"
    run grep -q "user factory-reader: added" "${BATS_FILE_TMPDIR}/log-second"
    [ "${status}" -ne 0 ]
    # the changed password is the one that works
    [ "$(cat "${BATS_FILE_TMPDIR}/grant-factory-reader-second")" = ok ]
}


@test "the Job warns while tenant-admin's one-time password is unused, and keeps it in the Secret" {
    grep -qE '^WARNING user tenant-admin: one-time password not used yet \(user created [^)]+\); whoever can read Secret credential-iff-tenant-admin can claim the superuser' \
        "${BATS_FILE_TMPDIR}/log-first"
    grep -qx "Secret ${TENANT_SECRET}: left as it is, its one-time password is not used yet" "${BATS_FILE_TMPDIR}/log-first"
    [ "$(cat "${BATS_FILE_TMPDIR}/tenant-secret-first")" = "$(cat "${BATS_FILE_TMPDIR}/tenant-secret-original")" ]
}

@test "once tenant-admin has an own password, the next run empties the Secret's password and adds a status" {
    grep -qx "Secret ${TENANT_SECRET}: one-time password removed, it was used" "${BATS_FILE_TMPDIR}/log-second"
    run grep -q '^WARNING user tenant-admin' "${BATS_FILE_TMPDIR}/log-second"
    [ "${status}" -ne 0 ]
    f="${BATS_FILE_TMPDIR}/tenant-secret-second"
    [ "$(jq -r '.password // "" | @base64d' "${f}")" = "" ]
    [ "$(jq -r '.status | @base64d' "${f}")" = 'used: tenant-admin set an own password; this Secret holds no password' ]
    [ "$(jq -r '.username | @base64d' "${f}")" = tenant-admin ]
    # the own password still works
    [ "$(cat "${BATS_FILE_TMPDIR}/grant-tenant-admin-second")" = ok ]
}

@test "a further run leaves the emptied Secret as it is" {
    [ "$(cat "${BATS_FILE_TMPDIR}/tenant-secret-third")" = "$(cat "${BATS_FILE_TMPDIR}/tenant-secret-second")" ]
    grep -qx "Secret ${TENANT_SECRET}: holds no password, left as it is" "${BATS_FILE_TMPDIR}/log-third"
}

@test "an emptied Secret creates no tenant-admin, and the log says how to get a new one-time password" {
    [ ! -s "${BATS_FILE_TMPDIR}/tenant-admin-fifth" ]
    grep -qx "user tenant-admin: missing, not added: Secret ${TENANT_SECRET} holds no password (its one-time password was used); delete the Secret and upgrade for a new one" \
        "${BATS_FILE_TMPDIR}/log-fifth"
    grep -qx "Secret ${TENANT_SECRET}: left as it is, there is no user tenant-admin" "${BATS_FILE_TMPDIR}/log-fifth"
}

@test "a new one-time password in the Secret creates tenant-admin with it" {
    grep -qx "user tenant-admin: added with the password of Secret ${TENANT_SECRET} (one-time: Keycloak asks for a new one at the first sign-in)" \
        "${BATS_FILE_TMPDIR}/log-sixth"
    [ "$(cat "${BATS_FILE_TMPDIR}/tenant-admin-actions-sixth")" = '["UPDATE_PASSWORD"]' ]
    [[ "$(cat "${BATS_FILE_TMPDIR}/grant-tenant-admin-sixth")" == *"not fully set up"* ]]
    # and the Secret keeps it while it is unused
    [ "$(jq -r '.password | @base64d' "${BATS_FILE_TMPDIR}/tenant-secret-sixth")" = "${NEW_ONE_TIME_PASSWORD}" ]
}

@test "the upgrade removes the extra roles of xana-user-admin's service account and names each" {
    # the extras took effect
    jq -e '.realm | index("Tenant-Admin")' "${BATS_FILE_TMPDIR}/uadmin-roles-extras" > /dev/null
    jq -e '.clients.scorpio | index("Factory-Admin")' "${BATS_FILE_TMPDIR}/uadmin-roles-extras" > /dev/null
    [ "$(jq -c '{realm, clients: (.clients | del(.account))}' "${BATS_FILE_TMPDIR}/uadmin-roles-fifth")" \
        = '{"realm":["default-roles-iff"],"clients":{"realm-management":["manage-users"]}}' ]
    for removed in scorpio/Factory-Admin fuseki/Factory-Reader realm/Tenant-Admin realm-management/query-clients; do
        grep -qx "client xana-user-admin: service account lost ${removed}, which it must not hold" "${BATS_FILE_TMPDIR}/log-fifth"
    done
}

@test "the upgrade removes the extra roles of xana's service account and names each" {
    jq -e '.clients.scorpio | index("Factory-Admin")' "${BATS_FILE_TMPDIR}/xana-roles-extras" > /dev/null
    [ "$(jq -c '{realm, clients: (.clients | del(.account))}' "${BATS_FILE_TMPDIR}/xana-roles-fifth")" \
        = '{"realm":["default-roles-iff"],"clients":{"scorpio":["Factory-Reader","Subscriber"]}}' ]
    for removed in scorpio/Factory-Admin realm-management/manage-users; do
        grep -qx "client xana: service account lost ${removed}, which it must not hold" "${BATS_FILE_TMPDIR}/log-fifth"
    done
}

@test "the upgrade takes the service accounts out of every group, names each, and their effective roles are theirs again" {
    # the groups took effect: both held scorpio's Factory-Admin and Tenant-Admin through them
    for c in xana xana-user-admin; do
        f="${BATS_FILE_TMPDIR}/$([ "${c}" = xana ] && echo xana || echo uadmin)-effective-extras"
        jq -e '(.scorpio | index("Factory-Admin")) and (.realm | index("Tenant-Admin"))' "${f}" > /dev/null
    done
    [ "$(jq -c .groups "${BATS_FILE_TMPDIR}/xana-effective-extras")" = "[\"/${TEST_GROUP}\"]" ]
    [ "$(jq -c .groups "${BATS_FILE_TMPDIR}/uadmin-effective-extras")" = "[\"/${TEST_GROUP}/readers\"]" ]
    grep -qx "client xana: service account left group /${TEST_GROUP}, which it must not be in" "${BATS_FILE_TMPDIR}/log-fifth"
    grep -qx "client xana-user-admin: service account left group /${TEST_GROUP}/readers, which it must not be in" "${BATS_FILE_TMPDIR}/log-fifth"
    # afterwards in no group, and holding in effect only their own roles and the default role's
    [ "$(cat "${BATS_FILE_TMPDIR}/xana-effective-fifth")" \
        = '{"groups":[],"realm":["default-roles-iff","offline_access","uma_authorization"],"scorpio":["Factory-Reader","Subscriber"]}' ]
    [ "$(cat "${BATS_FILE_TMPDIR}/uadmin-effective-fifth")" \
        = '{"groups":[],"realm":["default-roles-iff","offline_access","uma_authorization"],"scorpio":[]}' ]
    for c in xana xana-user-admin; do
        grep -qx "client ${c}: service account's effective roles are exactly those its roles and default-roles-iff imply" "${BATS_FILE_TMPDIR}/log-fifth"
    done
}

@test "every run checks the service accounts' effective roles" {
    for log in first second third fourth fifth sixth; do
        for c in xana xana-user-admin; do
            grep -qx "client ${c}: service account's effective roles are exactly those its roles and default-roles-iff imply" "${BATS_FILE_TMPDIR}/log-${log}"
        done
        run grep -q '^ERROR' "${BATS_FILE_TMPDIR}/log-${log}"
        [ "${status}" -ne 0 ]
    done
}

@test "the upgrade leaves a disabled service-account user disabled, and warns" {
    [ "$(cat "${BATS_FILE_TMPDIR}/xana-enabled-fifth")" = false ]
    grep -qx "WARNING client xana: its service-account user service-account-xana is disabled, left disabled" "${BATS_FILE_TMPDIR}/log-fifth"
}

@test "with the service accounts as they should be, a run removes nothing" {
    run grep -c 'service account lost\|service account left group' "${BATS_FILE_TMPDIR}/log-sixth"
    [ "${output}" = 0 ]
    run grep -q 'is disabled' "${BATS_FILE_TMPDIR}/log-sixth"
    [ "${status}" -ne 0 ]
    [ "$(cat "${BATS_FILE_TMPDIR}/uadmin-roles-sixth")" = "$(cat "${BATS_FILE_TMPDIR}/uadmin-roles-fifth")" ]
    [ "$(cat "${BATS_FILE_TMPDIR}/xana-roles-sixth")" = "$(cat "${BATS_FILE_TMPDIR}/xana-roles-fifth")" ]
}

@test "a weakened xana-operator loses its web origin" {
    [ "$(jq -c .client.webOrigins "${BATS_FILE_TMPDIR}/operator-weakened")" = '["*"]' ]
    [ "$(jq -c .client.webOrigins "${BATS_FILE_TMPDIR}/operator-second")" = '[]' ]
}

@test "the Job's log holds none of the passwords and client secrets it reads" {
    secret_values > "${BATS_TEST_TMPDIR}/values"
    [ "$(grep -c . "${BATS_TEST_TMPDIR}/values")" -ge 8 ]
    for log in first second third fourth fifth sixth; do
        [ -s "${BATS_FILE_TMPDIR}/log-${log}" ]
        while IFS= read -r value; do
            [ -n "${value}" ] || continue
            run grep -qF -- "${value}" "${BATS_FILE_TMPDIR}/log-${log}"
            [ "${status}" -ne 0 ]
        done < "${BATS_TEST_TMPDIR}/values"
        run grep -qF -- "${NEW_ONE_TIME_PASSWORD}" "${BATS_FILE_TMPDIR}/log-${log}"
        [ "${status}" -ne 0 ]
    done
}

@test "the upgrade makes every client's tokens name the user by id, also a client made by hand" {
    # before: every client but those with a sub mapper of their own
    jq -e --arg c "${HAND_CLIENT}" 'index("scorpio") and index("device") and index($c)' "${BATS_FILE_TMPDIR}/without-sub-before"
    [ "$(cat "${BATS_FILE_TMPDIR}/without-sub-first")" = '[]' ]
    [ "$(cat "${BATS_FILE_TMPDIR}/hand-client-sub")" = yes ]
    grep -qx "client ${HAND_CLIENT}: client scope basic added, its tokens carry sub" "${BATS_FILE_TMPDIR}/log-first"
}

@test "a second run gives no client the scope basic again" {
    run ! grep -q 'basic' "${BATS_FILE_TMPDIR}/log-second"
}

@test "the upgrade gives every client that issues offline tokens the 30-day maximum, but device" {
    jq -e --arg c "${HAND_CLIENT}" '.device == "realm" and .scorpio == "2592000" and .[$c] == "2592000"
        and (del(.device) | all(.[]; . == "2592000"))' "${BATS_FILE_TMPDIR}/offline-maxima-first"
    run ! grep -q 'its offline sessions end' "${BATS_FILE_TMPDIR}/log-second"
}

@test "the upgrade leaves users only their password to change, and keeps the installation's own attribute" {
    # before: Keycloak's defaults
    [ "$(jq -c '[.edit.email, .carries, .gives, (.on | length)]' "${BATS_FILE_TMPDIR}/account-before")" != '[["admin"],["view-profile"],["account.view-profile"],0]' ]
    [ "$(cat "${BATS_FILE_TMPDIR}/account-first")" = "$(jq -n -S -c '{carries: ["view-profile"], default: ["view-profile"],
        edit: {email: ["admin"], firstName: ["admin"], lastName: ["admin"], username: ["admin"], "upgrade-test-shift": ["admin", "user"]},
        gives: ["account.view-profile"], on: [], scopes: ["basic", "profile", "roles"]}')" ]
    grep -qx "realm ${REALM}: users change only their password, checked" "${BATS_FILE_TMPDIR}/log-first"
}

@test "a second run changes nothing of what users may do with their account" {
    [ "$(cat "${BATS_FILE_TMPDIR}/account-second")" = "$(cat "${BATS_FILE_TMPDIR}/account-first")" ]
    run ! grep -qE "only administrators change|no longer carry|no longer implies|^action " "${BATS_FILE_TMPDIR}/log-second"
}
