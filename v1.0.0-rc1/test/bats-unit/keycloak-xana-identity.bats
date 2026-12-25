#!/usr/bin/env bats
# The Job's scripts are matched literally, so their ${...} stay unexpanded.
# shellcheck disable=SC2016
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
# The platform's identity for XANA's user management (openspec
# gh-1414-keycloak-xana-user-management, contracts/platform-identity), as the platform's
# keycloak release renders it: the roles, the default users and the tenant admin
# with their Secrets, the clients xana, xana-user-admin and xana-operator, their
# Secrets, and the post-upgrade Job that brings an existing realm up to date; and
# the realm's security settings
# (helm/keycloak-realm-security): events, session limits and brute-force
# protection, with their defaults and with an installation's own values. Also
# what the security review of the change added: xana-user-admin with only
# manage-users, the service accounts' roles set exactly, the tenant admin's
# one-time password withdrawn once used, default users only in the local
# environment, the redirect URI rules of xana-operator, and a Job that passes no
# secret as an argument.

ROOT="${BATS_TEST_DIRNAME}/../.."
bats_require_minimum_version 1.5.0

setup_file() {
    helmfile=""
    for candidate in "${RENDER_HELMFILE:-}" "${ROOT}/helm/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            helmfile=${candidate}
            break
        fi
    done
    export RENDERED="${BATS_FILE_TMPDIR}/keycloak.yaml"
    if [ -n "${helmfile}" ]; then
        (cd "${ROOT}/helm" && "${helmfile}" -l app=keycloak template 2>/dev/null) > "${RENDERED}"
        yq -o json -I0 'select(.kind == "KeycloakRealmImport") | .spec.realm' < "${RENDERED}" > "${BATS_FILE_TMPDIR}/realm.json"
        yq -o json -I0 'select(.kind == "Secret" or .kind == "Job")' < "${RENDERED}" \
            | jq -s . > "${BATS_FILE_TMPDIR}/objects.json"
        # the same release with an installation's own security settings
        cat > "${BATS_FILE_TMPDIR}/security-values.yaml" <<'EOF_VALUES'
keycloak:
  realmSecurity:
    events:
      expirationSeconds: 604800
      adminEventsExpiration: 86400
      types: [LOGIN_ERROR, UPDATE_PASSWORD]
    sessions:
      ssoSessionIdleTimeout: 3600
      ssoSessionMaxLifespan: 43200
    offlineSessions:
      idleTimeout: 864000
      deviceMaxLifespan: 7776000
      maxLifespan: 86400
    bruteForce:
      failureFactor: 5
      maxFailureWaitSeconds: 300
      maxTemporaryLockouts: 3
  defaultUsers:
    enabled: false
  tenantAdmin:
    enabled: false
  xanaOperator:
    loginTheme: keycloak
EOF_VALUES
        # an environment's own redirect URIs of xana-operator, and no default users; the
        # state values file cannot override what the local environment file sets, so
        # these are set here
        (cd "${ROOT}/helm" && "${helmfile}" --state-values-file "${BATS_FILE_TMPDIR}/security-values.yaml" \
            -l app=keycloak template \
            --set keycloak.defaultUsers.enabled=false \
            --set 'keycloak.xanaOperator.redirectUris={https://xana.example.com/api/auth/callback,https://xana.example.com/other/callback}' \
            --set 'keycloak.xanaOperator.postLogoutRedirectUris={https://xana.example.com/}' \
            2>/dev/null) > "${BATS_FILE_TMPDIR}/custom.yaml"
        yq -o json -I0 'select(.kind == "KeycloakRealmImport") | .spec.realm' \
            < "${BATS_FILE_TMPDIR}/custom.yaml" > "${BATS_FILE_TMPDIR}/custom-realm.json"
        yq -o json -I0 'select(.kind == "Job" and .metadata.name == "keycloak-xana-identity")' \
            < "${BATS_FILE_TMPDIR}/custom.yaml" > "${BATS_FILE_TMPDIR}/custom-job.json"
        yq -o json -I0 'select(.kind == "Secret")' < "${BATS_FILE_TMPDIR}/custom.yaml" \
            | jq -s . > "${BATS_FILE_TMPDIR}/custom-secrets.json"
        yq -o json -I0 'select(.kind == "ServiceAccount" or .kind == "Role" or .kind == "RoleBinding")' \
            < "${BATS_FILE_TMPDIR}/custom.yaml" | jq -s . > "${BATS_FILE_TMPDIR}/custom-rbac.json"
        # an environment that sets neither keycloak.defaultUsers.enabled nor xana-operator's
        # values: the local environment's file without them, in a copy of helm/
        cp -r "${ROOT}/helm" "${BATS_FILE_TMPDIR}/helm-plain"
        # yq on stdin and stdout: a confined yq may not see BATS_FILE_TMPDIR
        yq 'del(.keycloak.defaultUsers) | del(.keycloak.xanaOperator)' < "${ROOT}/helm/environment/default.yaml" \
            > "${BATS_FILE_TMPDIR}/helm-plain/environment/default.yaml"
        (cd "${BATS_FILE_TMPDIR}/helm-plain" && "${helmfile}" -l app=keycloak template 2>/dev/null) \
            > "${BATS_FILE_TMPDIR}/plain.yaml"
        # a platform on which the credential Secrets exist: lookup finds nothing in a
        # rendering, so a copy of the chart sees credential-iff-tenant-admin as the Job
        # leaves it once the one-time password was used (empty password, a status), and
        # credential-iff-factory-admin with an extra key
        cp -r "${ROOT}/helm" "${BATS_FILE_TMPDIR}/helm-used"
        used='(dict "data" (dict "username" "dGVuYW50LWFkbWlu" "password" "" "status" "dXNlZA=="))'
        kept='(dict "data" (dict "username" "ZmFjdG9yeS1hZG1pbg==" "password" "a2VwdC1wYXNzd29yZA==" "note" "aGFuZA=="))'
        tpl="${BATS_FILE_TMPDIR}/helm-used/charts/keycloak/templates"
        # a chart without the users' Secrets (before this change) has nothing to replace
        if [ -f "${tpl}/default-user-secrets.yaml" ]; then
            sed -i "s|(lookup \"v1\" \"Secret\" \$.Release.Namespace \$name)|(ternary ${used} (ternary ${kept} (dict) (eq \$name \"credential-iff-factory-admin\")) (eq \$name \"credential-iff-tenant-admin\"))|" \
                "${tpl}/default-user-secrets.yaml"
            sed -i "s|(lookup \"v1\" \"Secret\" \$.Release.Namespace (printf \"credential-iff-%s\" \$u.username))|(ternary ${used} (ternary ${kept} (dict) (eq \$u.username \"factory-admin\")) (eq \$u.username \"tenant-admin\"))|" \
                "${tpl}/keycloak-realm.yaml"
        fi
        (cd "${BATS_FILE_TMPDIR}/helm-used" && "${helmfile}" -l app=keycloak template 2>/dev/null) \
            > "${BATS_FILE_TMPDIR}/used.yaml"
    fi
    export HELMFILE="${helmfile}"
}

render_error() {  # render_error <helmfile template arguments...>: the error of a rendering expected to fail
    local out
    if out=$(cd "${ROOT}/helm" && "${HELMFILE}" -l app=keycloak template "$@" 2>&1 > /dev/null); then
        echo "rendered without error"
    else
        echo "${out}"
    fi
}

setup() {
    [ -s "${RENDERED}" ] || skip "no helmfile 0.x (set RENDER_HELMFILE)"
}

realm() {  # realm <jq expression on the realm>
    jq -c "$1" "${BATS_FILE_TMPDIR}/realm.json"
}

client() {  # client <clientId>
    realm ".clients[] | select(.clientId == \"$1\")"
}

user() {  # user <username>
    realm ".users[] | select(.username == \"$1\")"
}

secret() {  # secret <name>
    jq -c ".[] | select(.kind == \"Secret\" and .metadata.name == \"$1\")" "${BATS_FILE_TMPDIR}/objects.json"
}

job() {
    jq -c '.[] | select(.kind == "Job" and .metadata.name == "keycloak-xana-identity")' "${BATS_FILE_TMPDIR}/objects.json"
}

# The realm's security settings as the import renders them, and as the Job's
# script sets them, comparable with each other.
SESSION_KEYS='["ssoSessionIdleTimeout","ssoSessionMaxLifespan","rememberMe","offlineSessionIdleTimeout","offlineSessionMaxLifespanEnabled","offlineSessionMaxLifespan"]'
BRUTE_FORCE_KEYS='["bruteForceProtected","permanentLockout","maxTemporaryLockouts","failureFactor","waitIncrementSeconds","maxFailureWaitSeconds","maxDeltaTimeSeconds","quickLoginCheckMilliSeconds","minimumQuickLoginWaitSeconds"]'
EVENT_KEYS='["eventsEnabled","eventsExpiration","enabledEventTypes","adminEventsEnabled","adminEventsDetailsEnabled"]'

import_settings() {  # import_settings <realm.json> <keys as JSON>
    jq -c --argjson k "$2" '. as $r | reduce $k[] as $key ({}; .[$key] = $r[$key])' "$1"
}

job_settings() {  # job_settings <job.json> <the command's start, e.g. kc update events/config>: its -s key=value as JSON
    jq -r '.spec.template.spec.containers[0].args | join("\n")' "$1" \
        | sed -e ':a' -e '/\\$/N; s/\\\n//; ta' \
        | grep -F "$2" | grep -oE -- "-s '?[A-Za-z]+=[^ ']+" \
        | sed -E "s/^-s '?//" \
        | jq -R -s -c 'split("\n") | map(select(length > 0) | capture("^(?<k>[^=]+)=(?<v>.*)$"))
                       | map({(.k): (.v as $v | try ($v | fromjson) catch $v)}) | add'
}

# shellcheck disable=SC2016 # the ${id} and ${REALM} of the Job script are matched literally
operator_job_settings() {  # operator_job_settings <job script>: the -s values of the Job's update of xana-operator, as the client's JSON
    sed -e ':a' -e '/\\$/N; s/\\\n//; ta' <<<"$1" | grep -F 'kc update "clients/${id}" -r "${REALM}" -s ' \
        | python3 -c '
import json, shlex, sys
args = shlex.split(sys.stdin.read())
out = {}
for flag, value in zip(args, args[1:]):
    if flag != "-s":
        continue
    key, _, raw = value.partition("=")
    if key.startswith("attributes."):
        out.setdefault("attributes", {})[key[len("attributes."):].strip(chr(34))] = raw
        continue
    try:
        out[key] = json.loads(raw)
    except ValueError:
        out[key] = raw
print(json.dumps(out, separators=(",", ":")))'
}

heredoc() {  # heredoc <delimiter> <text>: the here-documents of the script on stdin that contain the text
    awk -v d="$1" -v t="$2" '$0 ~ "<<'"'"'?" d "'"'"'?$" {on = 1; buf = ""; next}
        on && $0 == d {if (index(buf, t)) printf "%s", buf; on = 0; next}
        on {buf = buf $0 "\n"}'
}

job_file() {
    job > "${BATS_FILE_TMPDIR}/job.json"
    echo "${BATS_FILE_TMPDIR}/job.json"
}

@test "the realm has the realm roles kms-admin and Tenant-Admin" {
    roles=$(realm '[.roles.realm[].name] | sort')
    [ "$(jq -c . <<<"${roles}")" = '["Tenant-Admin","kms-admin"]' ]
}

@test "the factory roles stay on scorpio and fuseki" {
    for c in scorpio fuseki; do
        names=$(realm "[.roles.client.${c}[].name]")
        jq -e 'index("Factory-Admin") and index("Factory-Reader")' <<<"${names}" > /dev/null
    done
}

@test "scorpio has the client role Subscriber, with a description" {
    role=$(realm '.roles.client.scorpio[] | select(.name == "Subscriber")')
    [ -n "${role}" ]
    [ "$(jq -r '.clientRole | tostring' <<<"${role}")" = true ]
    [ -n "$(jq -r '.description // empty' <<<"${role}")" ]
}

@test "realm_user is no Tenant-Admin on a new realm and keeps its roles" {
    u=$(user realm_user)
    [ -n "${u}" ]
    run jq -e '.realmRoles | index("Tenant-Admin")' <<<"${u}"
    [ "${status}" -ne 0 ]
    jq -e '.clientRoles.scorpio | index("Factory-Admin")' <<<"${u}" > /dev/null
    jq -e '.clientRoles.fuseki | index("Factory-Admin")' <<<"${u}" > /dev/null
}

@test "xana and xana-user-admin are confidential clients with only the service-account flow" {
    for c in xana xana-user-admin; do
        cl=$(client "${c}")
        [ -n "${cl}" ]
        [ "$(jq -r '.publicClient | tostring' <<<"${cl}")" = false ]
        [ "$(jq -r '.serviceAccountsEnabled | tostring' <<<"${cl}")" = true ]
        for flow in standardFlowEnabled directAccessGrantsEnabled implicitFlowEnabled; do
            [ "$(jq -r ".${flow} | tostring" <<<"${cl}")" = false ]
        done
    done
}

@test "xana does not use the factory-admin scope, which would make it Factory-Admin" {
    [ -n "$(client xana)" ]
    run jq -e '.defaultClientScopes | index("factory-admin")' <<<"$(client xana)"
    [ "${status}" -ne 0 ]
    run jq -e '.optionalClientScopes // [] | index("factory-admin")' <<<"$(client xana)"
    [ "${status}" -ne 0 ]
}

@test "xana's tokens are for the MQTT broker, through the mapper scorpio has" {
    mapper() {  # mapper <clientId>: its mqtt-broker-audience mapper without the id
        jq -c '.protocolMappers[]? | select(.name == "mqtt-broker-audience") | del(.id)' <<<"$(client "$1")"
    }
    m=$(mapper xana)
    [ -n "${m}" ]
    [ "$(jq -r .protocolMapper <<<"${m}")" = oidc-audience-mapper ]
    [ "$(jq -r '.config["included.client.audience"]' <<<"${m}")" = mqtt-broker ]
    [ "$(jq -r '.config["access.token.claim"]' <<<"${m}")" = true ]
    [ "$(jq -r '.config["id.token.claim"]' <<<"${m}")" = false ]
    [ "$(jq -S . <<<"${m}")" = "$(jq -S . <<<"$(mapper scorpio)")" ]
}

@test "xana's service account holds exactly scorpio's Factory-Reader and Subscriber" {
    u=$(user service-account-xana)
    [ "$(jq -r .serviceAccountClientId <<<"${u}")" = xana ]
    [ "$(jq -c '.clientRoles' <<<"${u}")" = '{"scorpio":["Factory-Reader","Subscriber"]}' ]
    # no realm role but the realm's default role
    [ "$(jq -c '.realmRoles' <<<"${u}")" = '["default-roles-iff"]' ]
}

@test "xana-user-admin's service account holds exactly manage-users" {
    u=$(user service-account-xana-user-admin)
    [ "$(jq -r .serviceAccountClientId <<<"${u}")" = xana-user-admin ]
    # not view-clients, which reads every client's secret in Keycloak 25, nor view-realm,
    # query-clients, view-users or query-users
    [ "$(jq -c '.clientRoles' <<<"${u}")" = '{"realm-management":["manage-users"]}' ]
    [ "$(jq -c '.realmRoles' <<<"${u}")" = '["default-roles-iff"]' ]
}

@test "each XANA client's Secret has its id and secret and is backed up" {
    for c in xana xana-user-admin; do
        s=$(secret "keycloak-client-secret-${c}")
        [ "$(jq -r .apiVersion <<<"${s}")" = v1 ]
        [ "$(jq -r '.data.CLIENT_ID | @base64d' <<<"${s}")" = "${c}" ]
        [ "$(jq -r '.data.CLIENT_SECRET | @base64d | length' <<<"${s}")" -ge 32 ]
        [ "$(jq -r '.metadata.labels["velero-backup"]' <<<"${s}")" = true ]
    done
}

@test "the import gives each client the secret of its Secret" {
    for c in xana xana-user-admin; do
        [ -n "$(client "${c}")" ]
        [ "$(jq -r .secret <<<"$(client "${c}")")" \
            = "$(jq -r '.data.CLIENT_SECRET | @base64d' <<<"$(secret "keycloak-client-secret-${c}")")" ]
    done
}

@test "the two clients have different secrets" {
    [ "$(jq -r .data.CLIENT_SECRET <<<"$(secret keycloak-client-secret-xana)")" \
        != "$(jq -r .data.CLIENT_SECRET <<<"$(secret keycloak-client-secret-xana-user-admin)")" ]
}

@test "a post-upgrade hook Job brings an existing realm up to date" {
    j=$(job)
    [ -n "${j}" ]
    [ "$(jq -r '.metadata.annotations["helm.sh/hook"]' <<<"${j}")" = post-upgrade ]
    # kept after a successful run, so that `kubectl logs job/keycloak-xana-identity --all-containers` shows
    # the last run's lines until the next upgrade replaces the Job
    [ "$(jq -r '.metadata.annotations["helm.sh/hook-delete-policy"]' <<<"${j}")" = before-hook-creation ]
}

@test "the Job's only credentials are the initial admin, the three client Secrets and the users' Secrets" {
    refs=$(jq -c '[.spec.template.spec.containers[].env[]?.valueFrom.secretKeyRef.name] | unique' <<<"$(job)")
    [ "${refs}" = '["credential-iff-factory-admin","credential-iff-factory-reader","credential-iff-kms-deployer-user","credential-iff-tenant-admin","keycloak-client-secret-xana","keycloak-client-secret-xana-operator","keycloak-client-secret-xana-user-admin","keycloak-initial-admin"]' ]
}

@test "the Job creates Subscriber on scorpio and gives it to xana, also when xana exists" {
    [ -n "$(job)" ]
    script=$(jq -r '.spec.template.spec.containers[0].args | join("\n")' <<<"$(job)")
    grep -qE 'client_role "\$\{SCORPIO\}" Subscriber "[^"]+"' <<<"${script}"
    # the mapping follows service_client, which returns 0 for a client that exists
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -A3 'if service_client "${XANA_ID}"' <<<"${script}" \
        | grep -qxE ' *exact_roles "\$\{XANA_ID\}" "\$\{SCORPIO\}" Factory-Reader Subscriber'
}

@test "the Job adds the mqtt-broker audience mapper to a xana that has none of that name" {
    [ -n "$(job)" ]
    script=$(jq -r '.spec.template.spec.containers[0].args | join("\n")' <<<"$(job)")
    grep -qx 'MQTT_BROKER="mqtt-broker"' <<<"${script}"
    # looked up by name on every run, so a retry or a second run adds nothing
    grep -qE 'kc get "clients/\$\{id\}/protocol-mappers/models"' <<<"${script}"
    grep -qE 'grep -qx mqtt-broker-audience' <<<"${script}"
    grep -qE 'kc create "clients/\$\{id\}/protocol-mappers/models"' <<<"${script}"
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    body=$(sed -n '/<<EOF_MAPPER/,/^EOF_MAPPER/p' <<<"${script}" | sed '1d;$d' | sed 's/\${MQTT_BROKER}/mqtt-broker/')
    [ "$(jq -c '{name, protocol, protocolMapper, config}' <<<"${body}")" \
        = '{"name":"mqtt-broker-audience","protocol":"openid-connect","protocolMapper":"oidc-audience-mapper","config":{"included.client.audience":"mqtt-broker","access.token.claim":"true","id.token.claim":"false"}}' ]
    grep -q 'mapper mqtt-broker-audience added' <<<"${script}"
}

@test "the Job's scripts neither trace nor print a secret" {
    [ "$(jq '.spec.template.spec.containers | length' <<<"$(job)")" = 2 ]
    for i in 0 1; do
        script=$(jq -r --argjson i "${i}" '.spec.template.spec.containers[$i].args | join("\n")' <<<"$(job)")
        [ -n "${script}" ]
        run ! grep -qE 'set -[a-z]*x|set -o xtrace' <<<"${script}"
        run ! grep -qE 'echo[^|]*\$\{?(TOKEN|ADMIN_PASSWORD|PASSWORD_[A-Z_]+|[A-Z_]*SECRET)\b' <<<"${script}"
    done
}

@test "the Job's scripts pass shellcheck" {
    command -v shellcheck > /dev/null || skip "no shellcheck"
    [ -n "$(job)" ]
    for i in 0 1; do
        jq -r --argjson i "${i}" '.spec.template.spec.containers[$i].args | join("\n")' <<<"$(job)" > "${BATS_TEST_TMPDIR}/job.sh"
        shellcheck -s sh "${BATS_TEST_TMPDIR}/job.sh"
    done
}

# ---------------------------------------------------------------------------
# The realm's security settings (helm/keycloak-realm-security)
# ---------------------------------------------------------------------------

@test "the realm records the security events for 30 days, and admin events with their details for 30 days" {
    [ "$(import_settings "${BATS_FILE_TMPDIR}/realm.json" "${EVENT_KEYS}")" \
        = '{"eventsEnabled":true,"eventsExpiration":2592000,"enabledEventTypes":["LOGIN","LOGIN_ERROR","LOGOUT","LOGOUT_ERROR","CODE_TO_TOKEN_ERROR","REFRESH_TOKEN_ERROR","CLIENT_LOGIN_ERROR","UPDATE_PASSWORD","UPDATE_PASSWORD_ERROR","RESET_PASSWORD","RESET_PASSWORD_ERROR","SEND_RESET_PASSWORD","UPDATE_EMAIL","UPDATE_PROFILE","UPDATE_TOTP","REMOVE_TOTP","EXECUTE_ACTIONS","IMPERSONATE","DELETE_ACCOUNT"],"adminEventsEnabled":true,"adminEventsDetailsEnabled":true}' ]
    # Keycloak's jpa event store deletes admin events after the realm attribute's seconds
    [ "$(realm .attributes.adminEventsExpiration)" = '"2592000"' ]
    # the existing listener stays
    [ "$(realm .eventsListeners)" = '["jboss-logging"]' ]
}

@test "the event types leave out the routine successful refreshes and client sign-ins" {
    for t in REFRESH_TOKEN CODE_TO_TOKEN CLIENT_LOGIN; do
        run jq -e --arg t "${t}" '.enabledEventTypes | index($t)' "${BATS_FILE_TMPDIR}/realm.json"
        [ "${status}" -ne 0 ]
    done
}

@test "an interactive session ends after 8 hours idle and 24 hours, an offline one after 30 days idle and a year" {
    [ "$(import_settings "${BATS_FILE_TMPDIR}/realm.json" "${SESSION_KEYS}")" \
        = '{"ssoSessionIdleTimeout":28800,"ssoSessionMaxLifespan":86400,"rememberMe":false,"offlineSessionIdleTimeout":2592000,"offlineSessionMaxLifespanEnabled":true,"offlineSessionMaxLifespan":31536000}' ]
    [ "$(realm '[.ssoSessionIdleTimeoutRememberMe, .ssoSessionMaxLifespanRememberMe]')" = '[0,0]' ]
}

@test "the device client's refresh tokens are offline tokens, through its default scope offline_access" {
    jq -e '.defaultClientScopes | index("offline_access")' <<<"$(client device)" > /dev/null
    jq -e '.defaultRoles | index("offline_access")' "${BATS_FILE_TMPDIR}/realm.json" > /dev/null
}

@test "repeated wrong passwords lock a user for a while, never for good" {
    [ "$(import_settings "${BATS_FILE_TMPDIR}/realm.json" "${BRUTE_FORCE_KEYS}")" \
        = '{"bruteForceProtected":true,"permanentLockout":false,"maxTemporaryLockouts":0,"failureFactor":10,"waitIncrementSeconds":60,"maxFailureWaitSeconds":900,"maxDeltaTimeSeconds":43200,"quickLoginCheckMilliSeconds":1000,"minimumQuickLoginWaitSeconds":60}' ]
}

@test "the Job sets the import's session and brute-force settings on an existing realm" {
    [ -n "$(job)" ]
    f=$(job_file)
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    [ "$(job_settings "${f}" 'kc update "realms/${REALM}"')" \
        = "$(import_settings "${BATS_FILE_TMPDIR}/realm.json" "$(jq -c -n --argjson a "${SESSION_KEYS}" --argjson b "${BRUTE_FORCE_KEYS}" '$a + $b')")" ]
}

@test "the Job sets the import's event settings on an existing realm, and not its listeners" {
    [ -n "$(job)" ]
    f=$(job_file)
    [ "$(job_settings "${f}" 'kc update events/config')" = "$(import_settings "${BATS_FILE_TMPDIR}/realm.json" "${EVENT_KEYS}")" ]
    script=$(jq -r '.spec.template.spec.containers[0].args | join("\n")' "${f}")
    run ! grep -q eventsListeners <<<"${script}"
    # update merges into the live representation; --no-merge would reset the rest (only
    # xana-operator's mappers are put back whole)
    run ! grep -- '--no-merge' <<<"$(grep -v -e 'protocol-mappers/models/\${mapper}' -e '^ *#' <<<"${script}")"
}

@test "an installation's own security values reach the realm import" {
    [ -s "${BATS_FILE_TMPDIR}/custom-realm.json" ]
    c="${BATS_FILE_TMPDIR}/custom-realm.json"
    [ "$(jq -c '[.ssoSessionIdleTimeout, .ssoSessionMaxLifespan, .eventsExpiration, .enabledEventTypes, .failureFactor, .maxFailureWaitSeconds]' "${c}")" \
        = '[3600,43200,604800,["LOGIN_ERROR","UPDATE_PASSWORD"],5,300]' ]
    [ "$(jq -c '[.maxTemporaryLockouts, .attributes.adminEventsExpiration]' "${c}")" = '[3,"86400"]' ]
    # the values not overridden keep their defaults
    [ "$(jq -c '[.waitIncrementSeconds, .bruteForceProtected, .adminEventsDetailsEnabled]' "${c}")" = '[60,true,true]' ]
}

@test "an installation's own security values reach the Job" {
    [ -s "${BATS_FILE_TMPDIR}/custom-job.json" ]
    c="${BATS_FILE_TMPDIR}/custom-realm.json"
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    [ "$(job_settings "${BATS_FILE_TMPDIR}/custom-job.json" 'kc update "realms/${REALM}"')" \
        = "$(import_settings "${c}" "$(jq -c -n --argjson a "${SESSION_KEYS}" --argjson b "${BRUTE_FORCE_KEYS}" '$a + $b')")" ]
    [ "$(job_settings "${BATS_FILE_TMPDIR}/custom-job.json" 'kc update events/config')" = "$(import_settings "${c}" "${EVENT_KEYS}")" ]
    grep -qE -- '-s attributes\.adminEventsExpiration=86400( |$)' \
        <<<"$(jq -r '.spec.template.spec.containers[0].args[0]' "${BATS_FILE_TMPDIR}/custom-job.json")"
}

@test "the Job sets the import's admin events' expiration, the realm attribute" {
    [ -n "$(job)" ]
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    sed -e ':a' -e '/\\$/N; s/\\\n//; ta' <<<"$(script)" | grep -F 'kc update "realms/${REALM}"' \
        | grep -qE -- "-s attributes\.adminEventsExpiration=$(realm .attributes.adminEventsExpiration | tr -d '"')( |\$)"
}

# ---------------------------------------------------------------------------
# The default users and the tenant admin (contracts/platform-identity)
# ---------------------------------------------------------------------------

DEFAULT_USERS='{
  "factory-admin": {"realmRoles": ["offline_access"], "clientRoles": {"scorpio": ["Factory-Admin"], "fuseki": ["Factory-Admin"]}},
  "factory-reader": {"realmRoles": ["offline_access"], "clientRoles": {"scorpio": ["Factory-Reader"], "fuseki": ["Factory-Reader"]}},
  "kms-deployer-user": {"realmRoles": ["kms-admin", "offline_access"], "clientRoles": {}},
  "tenant-admin": {"realmRoles": ["Tenant-Admin"], "clientRoles": {}}
}'

script() {  # the Job's script
    jq -r '.spec.template.spec.containers[0].args | join("\n")' <<<"$(job)"
}

user_roles() {  # user_roles <username>: its realm and client roles in the import, sorted
    jq -c '{realmRoles: ((.realmRoles // []) | sort), clientRoles: ((.clientRoles // {}) | map_values(sort))}' <<<"$(user "$1")"
}

@test "the default users and the tenant admin have exactly their roles" {
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        [ -n "$(user "${u}")" ]
        [ "$(user_roles "${u}" | jq -S -c .)" = "$(jq -S -c --arg u "${u}" '.[$u] | {realmRoles: (.realmRoles | sort), clientRoles: (.clientRoles | map_values(sort))}' <<<"${DEFAULT_USERS}")" ]
    done
}

@test "each default user has a profile Keycloak asks nothing about" {
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        r=$(user "${u}")
        [ "$(jq -r .enabled <<<"${r}")" = true ]
        [ -n "$(jq -r '.firstName // empty' <<<"${r}")" ]
        [ -n "$(jq -r '.lastName // empty' <<<"${r}")" ]
        [ "$(jq -r .email <<<"${r}")" = "${u}@example.com" ]
        [ "$(jq -r .emailVerified <<<"${r}")" = true ]
    done
}

@test "the default users have permanent passwords from their Secrets and no required action" {
    for u in factory-admin factory-reader kms-deployer-user; do
        r=$(user "${u}")
        [ "$(jq -c '.requiredActions // []' <<<"${r}")" = '[]' ]
        [ "$(jq -c '[.credentials[] | {type, temporary: (.temporary // false)}]' <<<"${r}")" = '[{"type":"password","temporary":false}]' ]
        [ "$(jq -r '.credentials[0].value' <<<"${r}")" = "$(jq -r '.data.password | @base64d' <<<"$(secret "credential-iff-${u}")")" ]
    done
}

@test "the tenant admin has a one-time password from its Secret and must change it" {
    r=$(user tenant-admin)
    [ "$(jq -c .requiredActions <<<"${r}")" = '["UPDATE_PASSWORD"]' ]
    [ "$(jq -c '[.credentials[] | {type, temporary}]' <<<"${r}")" = '[{"type":"password","temporary":true}]' ]
    [ "$(jq -r '.credentials[0].value' <<<"${r}")" = "$(jq -r '.data.password | @base64d' <<<"$(secret credential-iff-tenant-admin)")" ]
}

@test "each user's Secret has its username and an own generated password, and is backed up" {
    passwords=()
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        s=$(secret "credential-iff-${u}")
        [ "$(jq -r .apiVersion <<<"${s}")" = v1 ]
        [ "$(jq -r '.data.username | @base64d' <<<"${s}")" = "${u}" ]
        [ "$(jq -r '.data.password | @base64d | length' <<<"${s}")" -ge 32 ]
        [ "$(jq -r '.metadata.labels["velero-backup"]' <<<"${s}")" = true ]
        passwords+=("$(jq -r .data.password <<<"${s}")")
    done
    [ "$(printf '%s\n' "${passwords[@]}" | sort -u | wc -l)" -eq 4 ]
}

@test "turned off, there are neither default users, a tenant admin, nor their Secrets" {
    [ -s "${BATS_FILE_TMPDIR}/custom-realm.json" ]
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        [ -z "$(jq -c --arg u "${u}" '.users[] | select(.username == $u)' "${BATS_FILE_TMPDIR}/custom-realm.json")" ]
        [ -z "$(jq -c --arg n "credential-iff-${u}" '.[] | select(.metadata.name == $n)' "${BATS_FILE_TMPDIR}/custom-secrets.json")" ]
        run grep -qE -- "default_user ${u} |--uusername ${u} |credential-iff-${u}" <<<"$(jq -c . "${BATS_FILE_TMPDIR}/custom-job.json")"
        [ "${status}" -ne 0 ]
    done
    # realm_user and its Secret stay
    [ -n "$(jq -c '.users[] | select(.username == "realm_user")' "${BATS_FILE_TMPDIR}/custom-realm.json")" ]
}

@test "the Job creates a missing user with the password of its Secret, temporary only for the tenant admin" {
    [ -n "$(job)" ]
    s=$(script)
    for u in factory-admin factory-reader kms-deployer-user; do
        grep -qE "^ *if default_user ${u} [A-Za-z]+ [A-Za-z]+ \"\\\$\{PASSWORD_[A-Z_]+\}\" false; then$" <<<"${s}"
    done
    grep -qE '^ *if default_user tenant-admin [A-Za-z]+ [A-Za-z]+ "\$\{PASSWORD_TENANT_ADMIN\}" true; then$' <<<"${s}"
    # the password on stdin: a here-document, never -s credentials=…
    body=$(sed -n '/^ *default_user() {/,/^ *}/p' <<<"${s}")
    grep -qF 'kc create users -r "${REALM}" -f - > /dev/null <<EOF_USER' <<<"${body}"
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF '"credentials": [{"type": "password", "value": "$(json_string "$4")", "temporary": $5}]' <<<"${body}"
    # each password variable comes from the user's own Secret
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        var=PASSWORD_$(tr 'a-z-' 'A-Z_' <<<"${u}")
        [ "$(jq -c --arg v "${var}" '.spec.template.spec.containers[0].env[] | select(.name == $v) | .valueFrom.secretKeyRef' <<<"$(job)")" \
            = "{\"name\":\"credential-iff-${u}\",\"key\":\"password\"}" ]
    done
}

@test "the Job never sets the password of a user that exists" {
    [ -n "$(job)" ]
    s=$(script)
    # the password goes only into the creation of a user that is missing
    run grep -q 'set-password\|reset-password' <<<"${s}"
    [ "${status}" -ne 0 ]
    body=$(sed -n '/^ *default_user() {/,/^ *}/p' <<<"${s}")
    grep -qF 'exists, password not changed' <<<"${body}"
    grep -q 'kc create users' <<<"${body}"
    grep -q 'requiredActions' <<<"${body}"
}

@test "the Job logs whether it added a default user with its Secret's password or found it existing" {
    [ -n "$(job)" ]
    s=$(script)
    body=$(sed -n '/^ *default_user() {/,/^ *}/p' <<<"${s}")
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'echo "user $1: exists, password not changed; the password in Secret credential-iff-$1 may not apply to it"' <<<"${body}"
    # shellcheck disable=SC2016
    grep -qF 'echo "user $1: added with the password of Secret credential-iff-$1${note}"' <<<"${body}"
    grep -qF "note=' (one-time: Keycloak asks for a new one at the first sign-in)'" <<<"${body}"
    # the old lines are gone, the roles line stays
    run grep -qE 'present, its password left as it is|added \(password temporary' <<<"${s}"
    [ "${status}" -ne 0 ]
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        grep -qx " *echo \"user ${u}: holds its roles\"" <<<"${s}"
    done
    # the Secret named in the log is the one the password comes from
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        var=PASSWORD_$(tr 'a-z-' 'A-Z_' <<<"${u}")
        grep -qE "^ *if default_user ${u} .*\"\\\$\{${var}\}\"" <<<"${s}"
        [ "$(jq -r --arg v "${var}" '.spec.template.spec.containers[0].env[] | select(.name == $v) | .valueFrom.secretKeyRef.name' <<<"$(job)")" \
            = "credential-iff-${u}" ]
    done
}

@test "turned on, the Job has a part for each default user (the negative test above is not vacuous)" {
    [ -n "$(job)" ]
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        grep -qE -- "default_user ${u} |--uusername ${u} |credential-iff-${u}" <<<"$(job)"
    done
}

@test "the Job gives each default user and the tenant admin the roles of the import" {
    [ -n "$(job)" ]
    s=$(script)
    for u in factory-admin factory-reader kms-deployer-user tenant-admin; do
        got=$(grep -E -- "--uusername ${u} " <<<"${s}" | sed -E 's/.*--uusername [^ ]+ //' \
            | jq -R -s -c 'split("\n") | map(select(length > 0)
                | capture("^(--cclientid (?<c>[^ ]+) )?--rolename (?<r>[^ ]+)$"))
                | {realmRoles: (map(select(.c == null) | .r) | sort),
                   clientRoles: (map(select(.c != null)) | group_by(.c) | map({key: .[0].c, value: (map(.r) | sort)}) | from_entries)}')
        [ "$(jq -S -c . <<<"${got}")" = "$(user_roles "${u}" | jq -S -c .)" ]
    done
}

@test "the Job no longer gives realm_user Tenant-Admin" {
    [ -n "$(job)" ]
    run grep -E -- '--uusername "?\$\{REALM_USER\}"? .*Tenant-Admin' <<<"$(script)"
    [ "${status}" -ne 0 ]
}

# ---------------------------------------------------------------------------
# XANA's operator client (contracts/platform-identity)
# ---------------------------------------------------------------------------

OPERATOR_SCOPE='{"realm":["Tenant-Admin","kms-admin"],"scorpio":["Factory-Admin","Factory-Reader","Subscriber"],"fuseki":["Factory-Admin","Factory-Reader"]}'

@test "xana-operator is confidential, with only the standard flow and PKCE S256" {
    c=$(client xana-operator)
    [ -n "${c}" ]
    [ "$(jq -c '{publicClient, standardFlowEnabled, implicitFlowEnabled, directAccessGrantsEnabled, serviceAccountsEnabled, fullScopeAllowed, frontchannelLogout}' <<<"${c}")" \
        = '{"publicClient":false,"standardFlowEnabled":true,"implicitFlowEnabled":false,"directAccessGrantsEnabled":false,"serviceAccountsEnabled":false,"fullScopeAllowed":false,"frontchannelLogout":false}' ]
    [ "$(jq -r '.attributes["pkce.code.challenge.method"]' <<<"${c}")" = S256 ]
    [ "$(jq -r '.attributes["oauth2.device.authorization.grant.enabled"]' <<<"${c}")" = false ]
    [ "$(jq -r '.attributes["oidc.ciba.grant.enabled"]' <<<"${c}")" = false ]
}

@test "xana-operator redirects only to the local environment's XANA, without wildcards" {
    c=$(client xana-operator)
    [ "$(jq -c .redirectUris <<<"${c}")" = '["http://xana.local/api/auth/callback"]' ]
    [ "$(jq -r '.attributes["post.logout.redirect.uris"]' <<<"${c}")" = 'http://xana.local/' ]
    [ "$(jq -c '.webOrigins // []' <<<"${c}")" = '[]' ]
    run grep -q '\*' <<<"$(jq -c '[.redirectUris, .attributes["post.logout.redirect.uris"]]' <<<"${c}")"
    [ "${status}" -ne 0 ]
}

@test "outside the local environment the redirect URIs default to none" {
    grep -qF '.StateValues | get "keycloak.xanaOperator.redirectUris" (list)' "${ROOT}/helm/values.yaml.gotmpl"
    grep -qF '.StateValues | get "keycloak.xanaOperator.postLogoutRedirectUris" (list)' "${ROOT}/helm/values.yaml.gotmpl"
    for env in production oep; do
        run grep -q 'xana.local' "${ROOT}/helm/environment/${env}.yaml"
        [ "${status}" -ne 0 ]
    done
}

@test "an installation's own redirect URIs reach the import and the Job" {
    c=$(jq -c '.clients[] | select(.clientId == "xana-operator")' "${BATS_FILE_TMPDIR}/custom-realm.json")
    [ "$(jq -c .redirectUris <<<"${c}")" = '["https://xana.example.com/api/auth/callback","https://xana.example.com/other/callback"]' ]
    [ "$(jq -r '.attributes["post.logout.redirect.uris"]' <<<"${c}")" = 'https://xana.example.com/' ]
    body=$(operator_job_settings "$(jq -r '.spec.template.spec.containers[0].args | join("\n")' "${BATS_FILE_TMPDIR}/custom-job.json")")
    [ "$(jq -c '[.redirectUris, .attributes["post.logout.redirect.uris"]]' <<<"${body}")" \
        = '[["https://xana.example.com/api/auth/callback","https://xana.example.com/other/callback"],"https://xana.example.com/"]' ]
}

@test "xana-operator has scorpio's default scopes but offline_access and basic, and no optional scope" {
    # basic only puts sub into tokens, for which xana-operator has a mapper of its own
    c=$(client xana-operator)
    [ "$(jq -c '.defaultClientScopes | sort' <<<"${c}")" = "$(jq -c '.defaultClientScopes - ["offline_access", "basic"] | sort' <<<"$(client scorpio)")" ]
    run jq -e '.defaultClientScopes | index("offline_access")' <<<"${c}"
    [ "${status}" -ne 0 ]
    [ "$(jq -c '.optionalClientScopes // []' <<<"${c}")" = '[]' ]
}

@test "xana-operator's tokens carry scorpio's mappers: the mqtt-broker audience and the IFRIC claims" {
    mappers() {  # mappers <clientId>: its mappers without ids, sorted by name; sub is xana-operator's own
        jq -c '[.protocolMappers[]? | del(.id) | select(.name != "sub")] | sort_by(.name)' <<<"$(client "$1")"
    }
    [ "$(jq -c '[.[].name]' <<<"$(mappers xana-operator)")" = '["ifric_company_id","ifric_factory_id","mqtt-broker-audience"]' ]
    [ "$(mappers xana-operator)" = "$(mappers scorpio)" ]
}

@test "xana-operator's access tokens name the user by sub, without the client scope basic" {
    # Keycloak 25 adds sub only through its client scope basic, which a realm imported
    # before Keycloak 25 lacks; XANA names the operator by it
    m=$(jq -c '.protocolMappers[] | select(.name == "sub") | del(.id)' <<<"$(client xana-operator)")
    [ "$(jq -r .protocolMapper <<<"${m}")" = oidc-sub-mapper ]
    [ "$(jq -r '.config["access.token.claim"]' <<<"${m}")" = true ]
}

@test "xana-operator's tokens may carry exactly the platform's roles, not offline_access" {
    got=$(realm '{realm: ([.scopeMappings[] | select(.client == "xana-operator") | .roles[]] | sort),
                  scorpio: ([.clientScopeMappings.scorpio[]? | select(.client == "xana-operator") | .roles[]] | sort),
                  fuseki: ([.clientScopeMappings.fuseki[]? | select(.client == "xana-operator") | .roles[]] | sort)}')
    [ "${got}" = "${OPERATOR_SCOPE}" ]
    # no other client's roles
    [ "$(realm '[.clientScopeMappings | to_entries[] | select(.value[] | .client == "xana-operator") | .key] | unique')" = '["fuseki","scorpio"]' ]
}

@test "xana-operator's Secret has its id and an own secret, which the import gives it" {
    s=$(secret keycloak-client-secret-xana-operator)
    [ "$(jq -r .apiVersion <<<"${s}")" = v1 ]
    [ "$(jq -r '.data.CLIENT_ID | @base64d' <<<"${s}")" = xana-operator ]
    [ "$(jq -r '.data.CLIENT_SECRET | @base64d | length' <<<"${s}")" -ge 32 ]
    [ "$(jq -r '.metadata.labels["velero-backup"]' <<<"${s}")" = true ]
    [ "$(jq -r .secret <<<"$(client xana-operator)")" = "$(jq -r '.data.CLIENT_SECRET | @base64d' <<<"${s}")" ]
    [ "$(jq -r .data.CLIENT_SECRET <<<"${s}")" != "$(jq -r .data.CLIENT_SECRET <<<"$(secret keycloak-client-secret-xana)")" ]
}

@test "the Job sets xana-operator's security settings as the import has them, on every run" {
    [ -n "$(job)" ]
    s=$(script)
    body=$(operator_job_settings "${s}")
    [ -n "${body}" ]
    keys='["publicClient","standardFlowEnabled","implicitFlowEnabled","directAccessGrantsEnabled","serviceAccountsEnabled","fullScopeAllowed","frontchannelLogout","redirectUris","webOrigins"]'
    [ "$(jq -c --argjson k "${keys}" '. as $c | reduce $k[] as $key ({}; .[$key] = $c[$key])' <<<"${body}")" \
        = "$(jq -c --argjson k "${keys}" '. as $c | reduce $k[] as $key ({}; .[$key] = $c[$key])' <<<"$(client xana-operator)")" ]
    [ "$(jq -cS '.attributes' <<<"${body}")" = "$(jq -cS '.attributes' <<<"$(client xana-operator)")" ]
    # set on the live client field by field (Keycloak 25's kcadm sends an empty body for
    # `update --merge -f -`), outside any "if missing", and never its secret
    run grep -F -- '--merge -f -' <<<"${s}"
    [ "${status}" -ne 0 ]
    run jq -e 'has("secret")' <<<"${body}"
    [ "${status}" -ne 0 ]
}

@test "the Job creates a missing xana-operator with its Secret's secret and scorpio's default scopes but offline_access" {
    [ -n "$(job)" ]
    s=$(script)
    # the client's JSON on stdin (a here-document), with the secret from the environment
    json=$(heredoc EOF_CLIENT OPERATOR_SECRET <<<"${s}")
    [ -n "${json}" ]
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    json=$(sed -e 's/"$(json_string "${OPERATOR_ID}")"/"xana-operator"/' -e 's/"$(json_string "${OPERATOR_SECRET}")"/"s"/' <<<"${json}")
    [ "$(jq -c '.defaultClientScopes | sort' <<<"${json}")" = "$(jq -c '.defaultClientScopes | sort' <<<"$(client xana-operator)")" ]
    [ "$(jq -c '[.optionalClientScopes, .publicClient, .directAccessGrantsEnabled, .serviceAccountsEnabled, .secret]' <<<"${json}")" = '[[],false,false,false,"s"]' ]
}

@test "the Job removes offline_access from xana-operator's default and optional scopes" {
    [ -n "$(job)" ]
    s=$(script)
    grep -qF "grep ',offline_access\$'" <<<"${s}"
    for kind in default-client-scopes optional-client-scopes; do
        grep -qE "kc delete \"clients/\\\$\{id\}/${kind}/\\\$\{offline\}\"" <<<"${s}"
    done
}

@test "the Job gives xana-operator the scope mappings of the import" {
    [ -n "$(job)" ]
    s=$(script)
    got=$(grep -E '^ *operator_scope ' <<<"${s}" \
        | jq -R -s -c 'split("\n") | map(select(length > 0) | ltrimstr(" ") | sub("^ *operator_scope "; "") | split(" "))
            | group_by(.[0]) | map({key: .[0][0], value: (map(.[1]) | sort)}) | from_entries')
    [ "$(jq -S -c . <<<"${got}")" = "$(jq -S -c 'with_entries(.value |= sort)' <<<"${OPERATOR_SCOPE}")" ]
}

@test "the Job sets xana-operator's mappers by name" {
    [ -n "$(job)" ]
    s=$(script)
    for m in mqtt-broker-audience sub ifric_company_id ifric_factory_id; do
        grep -qE "^ *set_mapper \"\\\$\{id\}\" \"\\\$\{OPERATOR_ID\}\" ${m} <<" <<<"${s}"
    done
}

# ---------------------------------------------------------------------------
# XANA's login theme for xana-operator (contracts/platform-identity)
# ---------------------------------------------------------------------------

THEME="${ROOT}/Keycloak/themes/theme/xana/login"

@test "the realm keeps the login theme fusion, and only xana-operator has login_theme xana" {
    [ "$(realm .loginTheme)" = '"fusion"' ]
    [ "$(jq -r '.attributes.login_theme' <<<"$(client xana-operator)")" = xana ]
    [ "$(realm '[.clients[] | select(.attributes.login_theme? != null) | .clientId]')" = '["xana-operator"]' ]
}

@test "an installation's own login theme of xana-operator reaches the import and the Job" {
    grep -qF '.StateValues | get "keycloak.xanaOperator.loginTheme" "xana"' "${ROOT}/helm/values.yaml.gotmpl"
    c=$(jq -c '.clients[] | select(.clientId == "xana-operator")' "${BATS_FILE_TMPDIR}/custom-realm.json")
    [ "$(jq -r .attributes.login_theme <<<"${c}")" = keycloak ]
    [ "$(jq -r .loginTheme "${BATS_FILE_TMPDIR}/custom-realm.json")" = fusion ]
    body=$(operator_job_settings "$(jq -r '.spec.template.spec.containers[0].args | join("\n")' "${BATS_FILE_TMPDIR}/custom-job.json")")
    [ "$(jq -r .attributes.login_theme <<<"${body}")" = keycloak ]
}

@test "the Job sets xana-operator's login theme on every run" {
    [ -n "$(job)" ]
    body=$(operator_job_settings "$(script)")
    [ "$(jq -r .attributes.login_theme <<<"${body}")" = xana ]
}

@test "the Keycloak image packs the login theme xana with parent base" {
    # the Dockerfile packs the whole themes directory into the providers' jar
    grep -qE '^COPY .*themes /themes$' "${ROOT}/Keycloak/Dockerfile"
    grep -qE 'zip -r [^ ]+\.jar theme META-INF' "${ROOT}/Keycloak/Dockerfile"
    jq -e '.themes[] | select(.name == "xana") | .types | index("login")' "${ROOT}/Keycloak/themes/META-INF/keycloak-themes.json" > /dev/null
    jq -e '.themes[] | select(.name == "fusion") | .types | index("login")' "${ROOT}/Keycloak/themes/META-INF/keycloak-themes.json" > /dev/null
    [ "$(grep -E '^parent=' "${THEME}/theme.properties")" = parent=base ]
    grep -qx 'styles=css/xana.css' "${THEME}/theme.properties"
    # no PatternFly: the class mappings name the theme's own classes
    run grep -E '^stylesCommon=.+' "${THEME}/theme.properties"
    [ "${status}" -ne 0 ]
    for f in template.ftl messages/messages_en.properties resources/css/xana.css; do
        [ -s "${THEME}/${f}" ]
    done
}

@test "the theme xana says Sign in to XANA and asks for an own password to continue to XANA" {
    m="${THEME}/messages/messages_en.properties"
    grep -qx 'loginAccountTitle=Sign in to XANA' "${m}"
    grep -qx 'loginTitle=Sign in to XANA' "${m}"
    grep -qx 'updatePasswordMessage=Set your own password to continue to XANA.' "${m}"
    # the template carries a marker the end-to-end tests look for
    grep -qF 'data-login-theme="xana"' "${THEME}/template.ftl"
}

@test "the theme xana loads nothing from outside Keycloak, and every image it names is in the theme" {
    [ -s "${THEME}/template.ftl" ]
    [ -s "${THEME}/resources/css/xana.css" ]
    # no absolute URL in a link, script, image or style (the licence headers' URLs are comments)
    run grep -nE '(href|src)="(https?:)?//|url\((["'"'"'])?(https?:)?//|@import' \
        "${THEME}/template.ftl" "${THEME}/resources/css/xana.css"
    [ "${status}" -ne 0 ]
    run grep -nE '@font-face' "${THEME}/resources/css/xana.css"
    [ "${status}" -ne 0 ]
    imgs=$(grep -ohE 'img/[A-Za-z0-9._-]+' "${THEME}/template.ftl" "${THEME}/resources/css/xana.css" | sort -u)
    [ -n "${imgs}" ]
    for img in ${imgs}; do
        [ -s "${THEME}/resources/${img}" ]
    done
    # the template offers no password-reset or registration link of its own
    run grep -nE 'loginResetCredentialsUrl|registrationUrl' "${THEME}/template.ftl"
    [ "${status}" -ne 0 ]
}


@test "a failed sign-in doesn't read as an unknown user, on the login themes fusion and xana" {
    # "Invalid user" sounds like "this user doesn't exist" for a wrong password too; Keycloak's own
    # wording, which the theme xana inherits from base, names both
    fusion="${ROOT}/Keycloak/themes/theme/fusion/login/messages/messages_en.properties"
    [ "$(grep -E '^invalidUserMessage=' "${fusion}")" = 'invalidUserMessage=Invalid username or password.' ]
    run grep -E '^invalidUserMessage=' "${THEME}/messages/messages_en.properties"
    [ "${status}" -ne 0 ]
    run grep -rE '=Invalid user$' "${ROOT}/Keycloak/themes/theme/fusion/login" "${THEME}"
    [ "${status}" -ne 0 ]
}

# ---------------------------------------------------------------------------
# xana-user-admin holds only manage-users; the service accounts' roles are set
# exactly on every upgrade (contracts/platform-identity)
# ---------------------------------------------------------------------------

kcadm_container() {  # the Job's container that talks to Keycloak
    jq -c '.spec.template.spec.containers[] | select(.name == "kcadm")' <<<"$(job)"
}

secret_container() {  # the Job's container that may patch the tenant admin's Secret
    jq -c '.spec.template.spec.containers[] | select(.name == "tenant-admin-secret")' <<<"$(job)"
}

@test "the Job gives xana-user-admin's service account exactly manage-users" {
    [ -n "$(job)" ]
    s=$(script)
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -A2 'if service_client "${USER_ADMIN_ID}"' <<<"${s}" \
        | grep -qxE ' *exact_roles "\$\{USER_ADMIN_ID\}" realm-management manage-users'
    for role in view-clients view-realm query-clients view-users query-users; do
        # in no command; the comments may say why not
        run grep -w -- "${role}" <<<"$(grep -v '^ *#' <<<"${s}")"
        [ "${status}" -ne 0 ]
    done
}

@test "the Job reads the service accounts' realm and client role mappings and removes every other role" {
    [ -n "$(job)" ]
    body=$(sed -n '/^ *exact_roles() {/,/^ *}$/p' <<<"$(script)")
    [ -n "${body}" ]
    # the wanted roles are added, so a run that stopped after creating a client completes them
    grep -qF 'kc add-roles -r "${REALM}" --uid "${uid}" --cclientid "${role_client}" ${add}' <<<"${body}"
    # every realm role but the realm's default role goes
    grep -qF 'kc get "users/${uid}/role-mappings/realm"' <<<"${body}"
    grep -qF '[ "${r}" != "${DEFAULT_ROLE}" ]' <<<"${body}"
    grep -qF 'kc remove-roles -r "${REALM}" --uid "${uid}" --rolename "${r}"' <<<"${body}"
    # every client's roles but the wanted ones of the one client go
    grep -qF 'kc get "users/${uid}/role-mappings" -r "${REALM}"' <<<"${body}"
    grep -qF 'kc remove-roles -r "${REALM}" --uid "${uid}" --cclientid "${c}" --rolename "${r}"' <<<"${body}"
    grep -qF "DEFAULT_ROLE=\$(kc get \"realms/\${REALM}\" --fields 'defaultRole(name)'" <<<"$(script)"
}

@test "the Job names each role it removes from a service account" {
    [ -n "$(job)" ]
    body=$(sed -n '/^ *exact_roles() {/,/^ *}$/p' <<<"$(script)")
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'echo "client ${sa_client}: service account lost realm/${r}, which it must not hold"' <<<"${body}"
    # shellcheck disable=SC2016
    grep -qF 'echo "client ${sa_client}: service account lost ${c}/${r}, which it must not hold"' <<<"${body}"
}

@test "the Job warns about a disabled service-account user and does not enable it" {
    [ -n "$(job)" ]
    s=$(script)
    body=$(sed -n '/^ *exact_roles() {/,/^ *}$/p' <<<"${s}")
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'echo "WARNING client ${sa_client}: its service-account user service-account-${sa_client} is disabled, left disabled"' <<<"${body}"
    run grep -qE 'enabled=true|"enabled": *true' <<<"${body}"
    [ "${status}" -ne 0 ]
    # no user is ever enabled by an update (users/profile is the realm's user profile, no user)
    run grep -E 'kc update "?users/' <<<"$(grep -v 'kc update users/profile ' <<<"${s}")"
    [ "${status}" -ne 0 ]
}

# ---------------------------------------------------------------------------
# The tenant admin's one-time password is withdrawn once used
# ---------------------------------------------------------------------------

@test "the Job warns while tenant-admin's one-time password is unused" {
    [ -n "$(job)" ]
    s=$(script)
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'echo "WARNING user tenant-admin: one-time password not used yet (user created ${created}); whoever can read Secret credential-iff-tenant-admin can claim the superuser: sign in now, or issue a new one-time password as helm/README.md says"' <<<"${s}"
    grep -qF "grep -q '\"UPDATE_PASSWORD\"'" <<<"${s}"
}

@test "the Job tells the tenant-admin-secret container one word, only after a complete run" {
    [ -n "$(job)" ]
    s=$(script)
    for word in absent pending used empty; do
        grep -qx " *TENANT_ADMIN_STATE=${word}" <<<"${s}"
    done
    # failed if the script stops; the word of a complete run is the last thing it writes
    grep -qF 'echo failed > "${HANDOFF}"' <<<"${s}"
    grep -qx 'trap on_exit EXIT' <<<"${s}"
    [ "$(grep -v '^ *$' <<<"${s}" | tail -1)" = 'echo "${TENANT_ADMIN_STATE}" > "${HANDOFF}"' ]
    # "used" needs a password in the Secret: an empty one reads as "empty"
    grep -B1 -x ' *TENANT_ADMIN_STATE=used' <<<"${s}" | grep -qF 'elif [ -n "${PASSWORD_TENANT_ADMIN}" ]; then'
}

@test "the tenant-admin-secret container empties the Secret's password and adds a status only on used" {
    c=$(secret_container)
    [ -n "${c}" ]
    s=$(jq -r '.args | join("\n")' <<<"${c}")
    grep -qx ' *SECRET_NAME=credential-iff-tenant-admin' <<<"${s}"
    # shellcheck disable=SC2016  # the script is matched literally, not expanded
    grep -qF 'URL="https://kubernetes.default.svc/api/v1/namespaces/iff/secrets/${SECRET_NAME}"' <<<"${s}"
    # one PATCH, in the branch of "used", that empties password and adds status
    [ "$(grep -c -- '-X PATCH' <<<"${s}")" = 1 ]
    sed -n '/^ *used)/,/;;/p' <<<"${s}" | grep -qF -- '-X PATCH'
    patch=$(grep -oE "\{\"data\": \{[^}]*\}\}" <<<"${s}")
    [ "$(jq -c '.data.password' <<<"${patch}")" = '""' ]
    [ "$(jq -r '.data.status | @base64d' <<<"${patch}")" = 'used: tenant-admin set an own password; this Secret holds no password' ]
    # shellcheck disable=SC2016
    grep -qF 'echo "Secret ${SECRET_NAME}: one-time password removed, it was used"' <<<"${s}"
    # the token in a header file, not in an argument
    grep -qF -- '-H @/tmp/auth-header' <<<"${s}"
    run grep -E -- '-H "Authorization' <<<"${s}"
    [ "${status}" -ne 0 ]
}

@test "only the tenant-admin-secret container has a Kubernetes token, and it has no Keycloak credential" {
    j=$(job)
    [ "$(jq -r '.spec.template.spec.automountServiceAccountToken' <<<"${j}")" = false ]
    [ "$(jq -r '.spec.template.spec.serviceAccountName' <<<"${j}")" = keycloak-xana-identity ]
    # the projected token volume, mounted only by tenant-admin-secret
    token_volumes=$(jq -c '[.spec.template.spec.volumes[] | select(.projected.sources[]?.serviceAccountToken) | .name]' <<<"${j}")
    [ "${token_volumes}" = '["kube-api-access"]' ]
    [ "$(jq -c '[.spec.template.spec.volumes[] | select(.name == "kube-api-access") | .projected.sources[] | select(.serviceAccountToken) | .serviceAccountToken.expirationSeconds]' <<<"${j}")" = '[600]' ]
    [ "$(jq -c '[.spec.template.spec.containers[] | select(.volumeMounts[]?.name == "kube-api-access") | .name]' <<<"${j}")" = '["tenant-admin-secret"]' ]
    # tenant-admin-secret: no environment from Secrets; kcadm: no token
    [ "$(jq -c '[.env[]?.valueFrom.secretKeyRef] | length' <<<"$(secret_container)")" = 0 ]
    [ "$(jq -c '[.volumeMounts[].mountPath]' <<<"$(kcadm_container)")" = '["/kcadm","/tmp","/handoff"]' ]
    [ "$(jq -r '.image' <<<"$(secret_container)")" = "$(yq -r 'select(.kind == "Job" and .metadata.name == "keycloak-kms-deployer-client") | .spec.template.spec.containers[0].image' < "${RENDERED}")" ]
}

@test "the Job's Role allows only get and patch on credential-iff-tenant-admin" {
    rbac=$(yq -o json -I0 'select(.kind == "ServiceAccount" or .kind == "Role" or .kind == "RoleBinding")' < "${RENDERED}" | jq -s -c .)
    [ "$(jq -c '[.[] | select(.metadata.name == "keycloak-xana-identity") | .kind] | sort' <<<"${rbac}")" = '["Role","RoleBinding","ServiceAccount"]' ]
    [ "$(jq -c '.[] | select(.kind == "Role" and .metadata.name == "keycloak-xana-identity") | .rules' <<<"${rbac}")" \
        = '[{"apiGroups":[""],"resources":["secrets"],"resourceNames":["credential-iff-tenant-admin"],"verbs":["get","patch"]}]' ]
    [ "$(jq -c '.[] | select(.kind == "RoleBinding" and .metadata.name == "keycloak-xana-identity") | [.roleRef.name, .subjects]' <<<"${rbac}")" \
        = '["keycloak-xana-identity",[{"kind":"ServiceAccount","name":"keycloak-xana-identity","namespace":"iff"}]]' ]
    [ "$(jq -r '.[] | select(.kind == "ServiceAccount" and .metadata.name == "keycloak-xana-identity") | .automountServiceAccountToken' <<<"${rbac}")" = false ]
}

@test "without the tenant admin there is neither the container nor its ServiceAccount, Role and RoleBinding" {
    [ -s "${BATS_FILE_TMPDIR}/custom-job.json" ]
    c="${BATS_FILE_TMPDIR}/custom-job.json"
    [ "$(jq -c '[.spec.template.spec.containers[].name]' "${c}")" = '["kcadm"]' ]
    [ "$(jq -r '.spec.template.spec.automountServiceAccountToken' "${c}")" = false ]
    [ "$(jq -r '.spec.template.spec.serviceAccountName // "none"' "${c}")" = none ]
    [ "$(jq -c '[.spec.template.spec.volumes[] | select(.projected)] | length' "${c}")" = 0 ]
    [ "$(jq -c '[.[] | select(.metadata.name == "keycloak-xana-identity")] | length' "${BATS_FILE_TMPDIR}/custom-rbac.json")" = 0 ]
    run grep -q 'TENANT_ADMIN_STATE\|HANDOFF' <<<"$(jq -r '.spec.template.spec.containers[0].args[0]' "${c}")"
    [ "${status}" -ne 0 ]
}

@test "an existing Secret keeps every key, an empty password included" {
    [ -s "${BATS_FILE_TMPDIR}/used.yaml" ]
    secret_in() {  # secret_in <name>
        yq -o json -I0 "select(.kind == \"Secret\" and .metadata.name == \"$1\") | .data" < "${BATS_FILE_TMPDIR}/used.yaml"
    }
    [ "$(secret_in credential-iff-tenant-admin | jq -S -c .)" = '{"password":"","status":"dXNlZA==","username":"dGVuYW50LWFkbWlu"}' ]
    [ "$(secret_in credential-iff-factory-admin | jq -S -c .)" = '{"note":"aGFuZA==","password":"a2VwdC1wYXNzd29yZA==","username":"ZmFjdG9yeS1hZG1pbg=="}' ]
}

@test "an emptied password creates no tenant-admin in the realm import, a kept one is the import's" {
    [ -s "${BATS_FILE_TMPDIR}/used.yaml" ]
    r=$(yq -o json -I0 'select(.kind == "KeycloakRealmImport") | .spec.realm' < "${BATS_FILE_TMPDIR}/used.yaml")
    [ -z "$(jq -c '.users[] | select(.username == "tenant-admin")' <<<"${r}")" ]
    [ "$(jq -r '.users[] | select(.username == "factory-admin") | .credentials[0].value' <<<"${r}")" = kept-password ]
}

@test "an emptied password creates no user in the Job either" {
    [ -n "$(job)" ]
    body=$(sed -n '/^ *default_user() {/,/^ *}/p' <<<"$(script)")
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -A1 -F 'elif [ -z "$4" ] && [ "$5" = true ]; then' <<<"${body}" \
        | grep -qF 'echo "user $1: missing, not added: Secret credential-iff-$1 holds no password (its one-time password was used); delete the Secret and upgrade for a new one"'
    # shellcheck disable=SC2016
    grep -A1 -F 'elif [ -z "$4" ]; then' <<<"${body}" | grep -qF 'echo "user $1: missing, not added: Secret credential-iff-$1 holds no password"'
}

# ---------------------------------------------------------------------------
# Default users only in the local environment
# ---------------------------------------------------------------------------

@test "the default users are off in the chart's values and on in the local environment" {
    grep -qF '.StateValues | get "keycloak.defaultUsers.enabled" false' "${ROOT}/helm/values.yaml.gotmpl"
    [ "$(yq '.keycloak.defaultUsers.enabled' < "${ROOT}/helm/environment/default.yaml")" = true ]
    for env in production oep; do
        [ "$(yq '.keycloak.defaultUsers.enabled // "unset"' < "${ROOT}/helm/environment/${env}.yaml")" = unset ]
    done
}

@test "an environment that does not turn them on has no default users, Secrets or Job part, but the tenant admin" {
    [ -s "${BATS_FILE_TMPDIR}/plain.yaml" ]
    p="${BATS_FILE_TMPDIR}/plain.yaml"
    r=$(yq -o json -I0 'select(.kind == "KeycloakRealmImport") | .spec.realm' < "${p}")
    script=$(yq -r 'select(.kind == "Job" and .metadata.name == "keycloak-xana-identity") | .spec.template.spec.containers[0].args[0]' < "${p}")
    [ -n "${script}" ]
    for u in factory-admin factory-reader kms-deployer-user; do
        [ -z "$(jq -c --arg u "${u}" '.users[] | select(.username == $u)' <<<"${r}")" ]
        [ -z "$(yq "select(.kind == \"Secret\" and .metadata.name == \"credential-iff-${u}\") | .metadata.name" < "${p}")" ]
        run grep -qE -- "default_user ${u} |--uusername ${u} |credential-iff-${u}" <<<"${script}"
        [ "${status}" -ne 0 ]
    done
    jq -e '.users[] | select(.username == "tenant-admin")' <<<"${r}" > /dev/null
    [ "$(yq 'select(.kind == "Secret" and .metadata.name == "credential-iff-tenant-admin") | .metadata.name' < "${p}")" = credential-iff-tenant-admin ]
    # and xana-operator has no redirect URI there
    [ "$(jq -c '.clients[] | select(.clientId == "xana-operator") | .redirectUris' <<<"${r}")" = '[]' ]
}

# ---------------------------------------------------------------------------
# xana-operator's redirect URIs and web origins
# ---------------------------------------------------------------------------

@test "a wildcard redirect URI fails the rendering, naming the value" {
    out=$(render_error --set 'keycloak.xanaOperator.redirectUris={https://xana.example.com/*}')
    [[ "${out}" == *'keycloak.xanaOperator.redirectUris: "https://xana.example.com/*" has a wildcard'* ]]
    out=$(render_error --set 'keycloak.xanaOperator.postLogoutRedirectUris={https://*.example.com/}')
    [[ "${out}" == *'keycloak.xanaOperator.postLogoutRedirectUris: "https://*.example.com/" has a wildcard'* ]]
}

@test "a redirect URI with a fragment fails the rendering" {
    out=$(render_error --set 'keycloak.xanaOperator.redirectUris={https://xana.example.com/cb#x}')
    [[ "${out}" == *'keycloak.xanaOperator.redirectUris: "https://xana.example.com/cb#x" has a fragment'* ]]
}

@test "a relative redirect URI fails the rendering" {
    out=$(render_error --set 'keycloak.xanaOperator.redirectUris={/api/auth/callback}')
    [[ "${out}" == *'keycloak.xanaOperator.redirectUris: "/api/auth/callback" is not an absolute https URI'* ]]
    out=$(render_error --set 'keycloak.xanaOperator.postLogoutRedirectUris={xana.example.com/}')
    [[ "${out}" == *'keycloak.xanaOperator.postLogoutRedirectUris: "xana.example.com/" is not an absolute https URI'* ]]
}

@test "a post-logout redirect URI + fails the rendering" {
    out=$(render_error --set 'keycloak.xanaOperator.postLogoutRedirectUris={+}')
    [[ "${out}" == *'keycloak.xanaOperator.postLogoutRedirectUris: "+" is not allowed'* ]]
}

@test "plain http fails the rendering unless allowHttpRedirectUris is true, which only the local environment sets" {
    grep -qF '.StateValues | get "keycloak.xanaOperator.allowHttpRedirectUris" false' "${ROOT}/helm/values.yaml.gotmpl"
    [ "$(yq '.keycloak.xanaOperator.allowHttpRedirectUris' < "${ROOT}/helm/environment/default.yaml")" = true ]
    out=$(render_error --set keycloak.xanaOperator.allowHttpRedirectUris=false \
        --set 'keycloak.xanaOperator.redirectUris={http://xana.example.com/api/auth/callback}' \
        --set 'keycloak.xanaOperator.postLogoutRedirectUris={https://xana.example.com/}')
    [[ "${out}" == *'keycloak.xanaOperator.redirectUris: "http://xana.example.com/api/auth/callback" uses plain http'* ]]
    # the local environment's own http URIs render, and so do https URIs elsewhere
    [ -s "${RENDERED}" ]
    [ "$(render_error --set keycloak.xanaOperator.allowHttpRedirectUris=false \
        --set 'keycloak.xanaOperator.redirectUris={https://xana.example.com/api/auth/callback}' \
        --set 'keycloak.xanaOperator.postLogoutRedirectUris={https://xana.example.com/}')" = "rendered without error" ]
}

@test "xana-operator has no web origins, in the import and after every run of the Job" {
    [ "$(jq -c '.webOrigins' <<<"$(client xana-operator)")" = '[]' ]
    [ "$(jq -c '.webOrigins' <<<"$(operator_job_settings "$(script)")")" = '[]' ]
}

# ---------------------------------------------------------------------------
# The Job's credentials, and no claim from a user attribute
# ---------------------------------------------------------------------------

@test "the Job's script passes no secret as an argument" {
    [ -n "$(job)" ]
    s=$(script)
    for forbidden in '--password' '--new-password' '--secret' '-s secret=' '-s "secret=' '-s credentials=' '-s "credentials=' 'set-password'; do
        run grep -qF -- "${forbidden}" <<<"${s}"
        [ "${status}" -ne 0 ]
    done
    run grep -qE 'set -[a-z]*x|set -o xtrace' <<<"${s}"
    [ "${status}" -ne 0 ]
    # KC_CLI_PASSWORD on the login line only, not exported
    [ "$(grep -c KC_CLI_PASSWORD <<<"${s}")" = 1 ]
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'until KC_CLI_PASSWORD="${ADMIN_PASSWORD}" "${KCADM}" config credentials --config "${KCADM_CONFIG}"' <<<"${s}"
    run grep -qE 'export +KC_CLI_PASSWORD' <<<"${s}"
    [ "${status}" -ne 0 ]
}

@test "the Job creates clients and users with their secrets from stdin" {
    [ -n "$(job)" ]
    s=$(script)
    # every create of a client or a user reads its JSON from stdin
    creates=$(grep -E 'kc create (clients|users) ' <<<"${s}")
    [ "$(wc -l <<<"${creates}")" = 3 ]
    run grep -vF -- '-f - > /dev/null <<EOF_' <<<"${creates}"
    [ -z "${output}" ]
    # the service clients' secret is the function's argument, the operator's the variable
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF '"secret": "$(json_string "$2")"' <<<"$(heredoc EOF_CLIENT secret <<<"${s}")"
    # shellcheck disable=SC2016
    grep -qF '"secret": "$(json_string "${OPERATOR_SECRET}")"' <<<"$(heredoc EOF_CLIENT secret <<<"${s}")"
}

@test "kcadm.sh's session lives in a memory emptyDir of the kcadm container only" {
    j=$(job)
    [ "$(jq -c '.spec.template.spec.volumes[] | select(.name == "kcadm-session") | .emptyDir.medium' <<<"${j}")" = '"Memory"' ]
    [ "$(jq -c '[.spec.template.spec.containers[] | select(.volumeMounts[]?.name == "kcadm-session") | .name]' <<<"${j}")" = '["kcadm"]' ]
    grep -qx 'KCADM_CONFIG=/kcadm/kcadm.config' <<<"$(script)"
    # shellcheck disable=SC2016  # the Job's script is matched literally, not expanded
    grep -qF 'kc() { "${KCADM}" "$@" --config "${KCADM_CONFIG}"; }' <<<"$(script)"
}

@test "the operator client's IFRIC claims are hard-coded, and neither it nor xana maps a user attribute" {
    for name in ifric_company_id ifric_factory_id; do
        [ "$(jq -r --arg n "${name}" '.protocolMappers[] | select(.name == $n) | .protocolMapper' <<<"$(client xana-operator)")" = oidc-hardcoded-claim-mapper ]
    done
    for c in xana xana-operator; do
        run jq -e '[.protocolMappers[]?.protocolMapper] | any(test("attribute"))' <<<"$(client "${c}")"
        [ "${status}" -ne 0 ]
        run jq -e '(.defaultClientScopes // []) + (.optionalClientScopes // []) | index("if-company")' <<<"$(client "${c}")"
        [ "${status}" -ne 0 ]
    done
}

# ---------------------------------------------------------------------------
# The security review of the implementation: groups and effective roles of the
# service accounts, strict values, no privileges, xana-operator's role scope and
# mappers set exactly
# ---------------------------------------------------------------------------

functions() {  # functions <name>...: these functions of the Job's script
    local f s
    s=$(script)
    for f in "$@"; do
        sed -n "/^${f}() {/,/^}/p" <<<"${s}"
    done
}

# exact_roles_with <responses dir>: runs the Job's exact_roles for xana against a stub of
# kcadm.sh that answers "kc get <path>" from <dir>/<path with / and ? as _> and records
# every call in <dir>/calls; prints its output, and "rc=<exit code>" last
exact_roles_with() {
    local dir=$1
    functions client_id exact_roles role_closure exact_effective > "${dir}/functions.sh"
    cat > "${dir}/run.sh" <<'EOF_RUN'
set -e
kc() {
    printf '%s\n' "$*" >> "${DIR}/calls"
    key="$1 $2"
    case "$*" in *" -q clientId="*) key="${key}?$(printf '%s\n' "$*" | sed -n 's/.* -q clientId=\([^ ]*\).*/\1/p')" ;; esac
    f="${DIR}/$(printf '%s' "${key}" | tr '/ ?' '___')"
    if [ -f "${f}" ]; then cat "${f}"; fi
}
REALM=iff
DEFAULT_ROLE=default-roles-iff
. "${DIR}/functions.sh"
exact_roles xana scorpio Factory-Reader Subscriber
EOF_RUN
    # the Keycloak image's /bin/sh is bash
    DIR="${dir}" bash --posix "${dir}/run.sh" 2>&1 && echo "rc=0" || echo "rc=$?"
}

stub_service_account() {  # stub_service_account <dir>: xana's service account as Keycloak answers for it
    local d=$1
    printf 'c-xana\n' > "${d}/get_clients_xana"
    printf 'c-scorpio\n' > "${d}/get_clients_scorpio"
    printf 'u1,true\n' > "${d}/get_clients_c-xana_service-account-user"
    printf 'default-roles-iff\n' > "${d}/get_users_u1_role-mappings_realm"
    printf '{\n  "realmMappings" : [ ]\n}\n' > "${d}/get_users_u1_role-mappings"
    printf 'r-default,true\n' > "${d}/get_roles_default-roles-iff"
    printf 'r-reader,false\n' > "${d}/get_clients_c-scorpio_roles_Factory-Reader"
    printf 'r-subscriber,false\n' > "${d}/get_clients_c-scorpio_roles_Subscriber"
    # the default role implies offline_access and account's manage-account, which implies manage-account-links
    printf 'r-offline,false\nr-manage-account,true\n' > "${d}/get_roles-by-id_r-default_composites"
    printf 'r-links,false\n' > "${d}/get_roles-by-id_r-manage-account_composites"
    printf 'r-default,default-roles-iff\nr-offline,offline_access\n' > "${d}/get_users_u1_role-mappings_realm_composite"
    printf 'c-scorpio,scorpio\nc-account,account\nc-xana,xana\n' > "${d}/get_clients"
    printf 'r-reader,Factory-Reader\nr-subscriber,Subscriber\n' > "${d}/get_users_u1_role-mappings_clients_c-scorpio_composite"
    printf 'r-manage-account,manage-account\nr-links,manage-account-links\n' > "${d}/get_users_u1_role-mappings_clients_c-account_composite"
}

@test "the Job takes a service account out of every group and names each" {
    [ -n "$(job)" ]
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    stub_service_account "${d}"
    printf 'g1,/data\ng2,/data/readers, with a comma\n' > "${d}/get_users_u1_groups"
    out=$(exact_roles_with "${d}")
    grep -qx 'delete users/u1/groups/g1 -r iff' "${d}/calls"
    grep -qx 'delete users/u1/groups/g2 -r iff' "${d}/calls"
    grep -qx 'client xana: service account left group /data, which it must not be in' <<<"${out}"
    grep -qx 'client xana: service account left group /data/readers, with a comma, which it must not be in' <<<"${out}"
    # the groups are read with their ids and paths, and left before the effective roles are read
    grep -qx 'get users/u1/groups -r iff --fields id,path --format csv --noquotes' "${d}/calls"
    [ "$(grep -n 'groups/g2' "${d}/calls" | cut -d: -f1)" -lt "$(grep -n 'role-mappings/realm/composite' "${d}/calls" | cut -d: -f1)" ]
    [ "$(tail -1 <<<"${out}")" = rc=0 ]
}

@test "the Job accepts effective roles that are exactly what the service account's roles and the default role imply" {
    [ -n "$(job)" ]
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    stub_service_account "${d}"
    out=$(exact_roles_with "${d}")
    grep -qx "client xana: service account's effective roles are exactly those its roles and default-roles-iff imply" <<<"${out}"
    [ "$(tail -1 <<<"${out}")" = rc=0 ]
    # in no group: nothing is left
    run ! grep -q '^delete users/u1/groups' "${d}/calls"
    # the effective roles of the realm and of every client are read
    for path in users/u1/role-mappings/realm/composite users/u1/role-mappings/clients/c-scorpio/composite \
            users/u1/role-mappings/clients/c-account/composite users/u1/role-mappings/clients/c-xana/composite; do
        grep -q "^get ${path} " "${d}/calls"
    done
    # and the composites of the composite roles only
    grep -q '^get roles-by-id/r-default/composites ' "${d}/calls"
    grep -q '^get roles-by-id/r-manage-account/composites ' "${d}/calls"
    run ! grep -q '^get roles-by-id/r-reader/composites ' "${d}/calls"
}

@test "the Job fails when a service account holds an effective role its roles do not imply" {
    [ -n "$(job)" ]
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    stub_service_account "${d}"
    # what a group added after the Job read the groups, or any other source, would give
    printf 'r-default,default-roles-iff\nr-offline,offline_access\nr-tenant,Tenant-Admin\n' > "${d}/get_users_u1_role-mappings_realm_composite"
    printf 'r-reader,Factory-Reader\nr-subscriber,Subscriber\nr-admin,Factory-Admin\n' > "${d}/get_users_u1_role-mappings_clients_c-scorpio_composite"
    out=$(exact_roles_with "${d}")
    grep -qx 'ERROR client xana: service account still holds realm/Tenant-Admin scorpio/Factory-Admin after the removals, which neither its roles nor default-roles-iff imply; stopping' <<<"${out}"
    run ! grep -q "effective roles are exactly" <<<"${out}"
    [ "$(tail -1 <<<"${out}")" = rc=1 ]
}

@test "the Job fails when a service account lacks an effective role its roles imply" {
    [ -n "$(job)" ]
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    stub_service_account "${d}"
    printf 'r-reader,Factory-Reader\n' > "${d}/get_users_u1_role-mappings_clients_c-scorpio_composite"
    out=$(exact_roles_with "${d}")
    grep -qx 'ERROR client xana: service account lacks the roles with the ids r-subscriber, which its roles and default-roles-iff imply; stopping' <<<"${out}"
    [ "$(tail -1 <<<"${out}")" = rc=1 ]
}

@test "the Job fails when it cannot read a client's effective roles of a service account" {
    [ -n "$(job)" ]
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    stub_service_account "${d}"
    functions client_id exact_roles role_closure exact_effective > "${d}/functions.sh"
    # a failed read stops the run instead of reading as "no role"
    out=$(DIR="${d}" bash --posix -c 'set -e
        kc() { case "$*" in *clients/c-account/composite*) return 1 ;; esac
               key="$1 $2"; case "$*" in *" -q clientId="*) key="${key}?$(printf "%s\n" "$*" | sed -n "s/.* -q clientId=\([^ ]*\).*/\1/p")" ;; esac
               f="${DIR}/$(printf "%s" "${key}" | tr "/ ?" "___")"; if [ -f "${f}" ]; then cat "${f}"; fi; }
        REALM=iff; DEFAULT_ROLE=default-roles-iff; . "${DIR}/functions.sh"
        exact_roles xana scorpio Factory-Reader Subscriber' 2>&1 && echo rc=0 || echo "rc=$?")
    [ "$(tail -1 <<<"${out}")" != rc=0 ]
    run ! grep -q "effective roles are exactly" <<<"${out}"
}

@test "the Job escapes quotes, backslashes and control characters for JSON" {
    [ -n "$(job)" ]
    s=$(script)
    # the escaping as the script defines it: JSON_CONTROL's loop and json_string
    sed -n '/^JSON_CONTROL=""$/,/^done$/p' <<<"${s}" > "${BATS_TEST_TMPDIR}/json.sh"
    functions json_string >> "${BATS_TEST_TMPDIR}/json.sh"
    [ "$(grep -c . "${BATS_TEST_TMPDIR}/json.sh")" -gt 8 ]
    value=$(printf 'a"b\\c\nd\te\001f\037g ü $(id) `id` \x27; x\r')
    json=$(VALUE="${value}" bash --posix -c '. "$1"; printf "{\"v\": \"%s\"}" "$(json_string "${VALUE}")"' sh "${BATS_TEST_TMPDIR}/json.sh")
    [ "$(jq -r .v <<<"${json}")" = "${value}" ]
    # and the escaped text has no control character left
    run ! grep -qP '[\x00-\x1f]' <<<"${json}"
}

@test "the Job's wait for Keycloak ends after 60 tries, failing the run" {
    [ -n "$(job)" ]
    s=$(script)
    body=$(sed -n '/^tries=0$/,/^done$/p' <<<"${s}")
    grep -qF 'if [ "${tries}" -ge 60 ]; then' <<<"${body}"
    grep -qF 'did not accept the admin of Secret keycloak-initial-admin within 60 tries (10 minutes), or is still the version before 26.8; stopping' <<<"${body}"
    grep -qx ' *exit 1' <<<"${body}"
    grep -qx ' *sleep 10' <<<"${body}"
}

@test "the Job's pod and both containers run without privileges, on a read-only root file system" {
    j=$(job)
    [ "$(jq -c '.spec.template.spec.securityContext' <<<"${j}")" = '{"runAsNonRoot":true,"seccompProfile":{"type":"RuntimeDefault"}}' ]
    for c in kcadm:1000 tenant-admin-secret:100; do
        [ "$(jq -c --arg n "${c%%:*}" '.spec.template.spec.containers[] | select(.name == $n) | .securityContext' <<<"${j}")" \
            = "{\"runAsUser\":${c#*:},\"allowPrivilegeEscalation\":false,\"readOnlyRootFilesystem\":true,\"capabilities\":{\"drop\":[\"ALL\"]}}" ]
    done
    # what they write goes to memory volumes, each container's /tmp its own
    [ "$(jq -c '[.spec.template.spec.volumes[] | select(.emptyDir) | {(.name): .emptyDir.medium}] | add' <<<"${j}")" \
        = '{"kcadm-session":"Memory","kcadm-tmp":"Memory","handoff":"Memory","curl-tmp":"Memory"}' ]
    [ "$(jq -c '.spec.template.spec.containers[] | select(.name == "kcadm") | [.volumeMounts[] | select(.mountPath == "/tmp") | .name]' <<<"${j}")" = '["kcadm-tmp"]' ]
    [ "$(jq -c '.spec.template.spec.containers[] | select(.name == "tenant-admin-secret") | [.volumeMounts[] | select(.mountPath == "/tmp") | .name]' <<<"${j}")" = '["curl-tmp"]' ]
    # the tenant-admin-secret container writes its header file to /tmp
    grep -qF '> /tmp/auth-header' <<<"$(jq -r '.spec.template.spec.containers[] | select(.name == "tenant-admin-secret") | .args[0]' <<<"${j}")"
}

# as --set takes them: \\ is one backslash; a list item has no comma
BAD_URI_PARTS=('"' "'" ' ' '$(id)' '`id`' ';id' '&id' '|id' '\\x' '<a>' '(a)' '[a]' '?a=1' '%zz' '!a' '@a' '^a')

@test "a redirect URI with a quote, blank, shell character, query or bad percent-encoding fails the rendering, naming the value" {
    for part in "${BAD_URI_PARTS[@]}"; do
        out=$(render_error --set "keycloak.xanaOperator.redirectUris={http://xana.local/api/auth/cb${part}}")
        [[ "${out}" == *'keycloak.xanaOperator.redirectUris: '*'is not of the form https://host[:port]/path'* ]] || { echo "${part}: ${out}"; false; }
        out=$(render_error --set "keycloak.xanaOperator.postLogoutRedirectUris={http://xana.local/${part}}")
        [[ "${out}" == *'keycloak.xanaOperator.postLogoutRedirectUris: '*'is not of the form'* ]] || { echo "${part}: ${out}"; false; }
    done
}

@test "a redirect URI with a newline or a bad host fails the rendering" {
    out=$(render_error --set "keycloak.xanaOperator.redirectUris={http://xana.local/a
b}")
    [[ "${out}" == *'keycloak.xanaOperator.redirectUris: "http://xana.local/a\nb" is not of the form'* ]]
    for uri in 'http://xa_na.local/' 'http://user@xana.local/' 'http://xana.local:port/' 'http://xana.local:123456/'; do
        out=$(render_error --set "keycloak.xanaOperator.redirectUris={${uri}}")
        [[ "${out}" == *'is not of the form'* ]] || { echo "${uri}: ${out}"; false; }
    done
}

@test "redirect URIs of the strict form render" {
    [ "$(render_error --set 'keycloak.xanaOperator.redirectUris={https://xana-1.example.com:8443/api/auth/call_back.v2~x%2Fy,http://xana.local}' \
        --set 'keycloak.xanaOperator.postLogoutRedirectUris={https://xana.example.com/}')" = "rendered without error" ]
}

@test "a login theme that is not a theme's name fails the rendering" {
    for theme in "xana' -s x='y" 'Xana' 'xana theme' 'xana;id' '$(id)' '../keycloak'; do
        out=$(render_error --set "keycloak.xanaOperator.loginTheme=${theme}")
        [[ "${out}" == *"keycloak.xanaOperator.loginTheme: "*"is not a theme's name"* ]] || { echo "${theme}: ${out}"; false; }
    done
    for theme in '' keycloak xana my-theme-2; do
        [ "$(render_error --set "keycloak.xanaOperator.loginTheme=${theme}")" = "rendered without error" ]
    done
}

@test "a value the Job writes into its script fails the rendering unless it has the form of its use" {
    for set in 'keycloak.xana.realm=iff"x' 'keycloak.scorpio.client=scorpio $(id)' 'keycloak.fuseki.client=fu`id`' \
            'keycloak.oisp.mqttBroker.client=mqtt;id' 'keycloak.realmTestUser.username=realm user' \
            'keycloak.internalAuthService.name=keycloak-service:1' 'keycloak.internalAuthService.port=80 80' \
            'keycloak.internalAuthService.path=/auth;id' 'keycloak.realmSecurity.bruteForce.enabled=true;id' \
            'keycloak.realmSecurity.events.adminEnabled=yes' 'keycloak.realmSecurity.events.types={LOGIN'"'"'}'; do
        out=$(render_error --set "${set}")
        [[ "${out}" == *"${set%%=*}: "* ]] || { echo "${set}: ${out}"; false; }
    done
}

@test "the Job sets xana-operator's scope mappings exactly: it removes any role scope that is not configured" {
    [ -n "$(job)" ]
    s=$(script)
    # operator_wanted accepts exactly the roles of the import's scope mappings
    wanted=$(sed -n '/^operator_wanted() {/,/^}/p' <<<"${s}" | sed -n 's/^ *\([^ ]*\)) return 0 ;;$/\1/p' | tr '|' '\n' | sort | jq -R -s -c 'split("\n") | map(select(length > 0))')
    [ "${wanted}" = "$(jq -c '[to_entries[] | .key as $c | .value[] | "\($c)/\(.)"] | sort' <<<"${OPERATOR_SCOPE}")" ]
    # every realm and client scope mapping is read, and what is not wanted is removed and named
    grep -qF 'held=$(kc get "clients/${id}/scope-mappings/realm" -r "${REALM}" --fields name --format csv --noquotes)' <<<"${s}"
    grep -qF 'held=$(kc get "clients/${id}/scope-mappings" -r "${REALM}")' <<<"${s}"
    grep -qF 'kc delete "clients/${id}/scope-mappings/realm" -r "${REALM}" -f -' <<<"${s}"
    grep -qF 'kc delete "clients/${id}/scope-mappings/clients/${scoped}" -r "${REALM}" -f -' <<<"${s}"
    grep -qF 'echo "client ${OPERATOR_ID}: scope realm ${r} removed, its tokens must not carry it"' <<<"${s}"
    grep -qF 'echo "client ${OPERATOR_ID}: scope ${c} ${r} removed, its tokens must not carry it"' <<<"${s}"
}

@test "the Job sets xana-operator's mappers exactly: each as configured, and no other" {
    [ -n "$(job)" ]
    s=$(script)
    body=$(sed -n '/^set_mapper() {/,/^}/p' <<<"${s}")
    # one that exists is put back whole, its config replaced rather than merged
    grep -qF 'kc update "clients/$1/protocol-mappers/models/${mapper}" -r "${REALM}" --no-merge -f -' <<<"${body}"
    grep -qF 'kc create "clients/$1/protocol-mappers/models" -r "${REALM}" -f - > /dev/null' <<<"${body}"
    # every other mapper goes; the names kept are those of the import's mappers
    kept=$(sed -n '/^printf .*\${models}.* | while IFS=, read -r mapper name; do$/,/^  done$/p' <<<"${s}" \
        | sed -n 's/^ *\([^ *]*\)) ;;$/\1/p' | tr '|' '\n' | sort | jq -R -s -c 'split("\n") | map(select(length > 0))')
    [ "${kept}" = "$(jq -c '[.protocolMappers[].name] | sort' <<<"$(client xana-operator)")" ]
    grep -qF 'kc delete "clients/${id}/protocol-mappers/models/${mapper}" -r "${REALM}"' <<<"${s}"
    grep -qF 'echo "client ${OPERATOR_ID}: mapper ${name} removed, it is not a configured one"' <<<"${s}"
}

# --- every token names its user by id (openspec gh-1410-keycloak-26, issue #1409) ---

@test "the realm import declares the client scope basic with the sub mapper, for new clients too" {
    s=$(realm '.clientScopes[] | select(.name == "basic")')
    [ "$(jq -c '[.protocol, .attributes["include.in.token.scope"]]' <<<"${s}")" = '["openid-connect","false"]' ]
    [ "$(jq -c '[.protocolMappers[] | {protocolMapper, access: .config["access.token.claim"], introspection: .config["introspection.token.claim"]}]' <<<"${s}")" \
        = '[{"protocolMapper":"oidc-sub-mapper","access":"true","introspection":"true"}]' ]
    [ "$(realm .defaultDefaultClientScopes)" = '["basic"]' ]
}

@test "every client of the realm import has basic or a sub mapper of its own" {
    [ "$(realm '.clients | length')" -gt 5 ]
    # realm-management issues no token; Keycloak itself owns it
    [ "$(realm '[.clients[] | select(.clientId != "realm-management")
        | select(((.defaultClientScopes // []) | index("basic") | not)
                 and ([.protocolMappers[]?.protocolMapper] | index("oidc-sub-mapper") | not)) | .clientId]')" = '[]' ]
}

sub_part() {  # sub_part <dir>: runs the Job's part that gives every client sub, with a kc that answers from files and records its calls
    {
        echo 'set -e; REALM=iff'
        # shellcheck disable=SC2016,SC2028 # expanded by the script that is run
        echo 'kc() { printf "%s\n" "$*" >> "$D/calls"
            # a kcadm.sh that read the rest of the clients would skip them
            case "$1 $2" in "update clients/"*) cat > /dev/null ;; esac
            # after the changes the realm answers with clients that have all of it
            if [ "$1 $2" = "get clients" ] && [ -f "$D/seen" ] && [ ! -f "$D/stuck" ]; then
                [ -f "$D/empty" ] || printf "[ {\n  \"id\" : \"c\",\n  \"clientId\" : \"x\",\n  \"defaultClientScopes\" : [ \"basic\" ]\n} ]\n"
                [ ! -f "$D/down" ] || return 1
                return 0
            fi
            [ "$1 $2" != "get clients" ] || touch "$D/seen"
            case "$*" in *"-f -"*) cat >> "$D/bodies" ;; esac
            f="$D/$1_$(printf "%s" "$2" | tr / _)"; if [ "$1" = create ] && [ "$2" = client-scopes ]; then echo "s-basic,basic" >> "$D/get_client-scopes"; fi
            [ -f "$f" ] || return 0
            # as kcadm.sh does, no attribute without (*)
            case "$*" in *"get clients "*"attributes(*)"*|*"get client-"*|*"get default-"*) cat "$f" ;; *) grep -v "max.lifespan" "$f" ;; esac; }'
        jq -r '.spec.template.spec.containers[0].args | join("\n")' "$(job_file)" \
            | sed -n "/^scope_id() {/,/every client's tokens carry sub, checked/p"
    } > "$1/script"
    D=$1 sh "$1/script"
}

sub_clients() {  # the answer of kcadm.sh for a realm's clients: each case the Job tells apart
    cat <<'EOF_CLIENTS'
[ {
  "id" : "c-old",
  "clientId" : "old, \"quoted\"",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "protocolMappers" : [ {
    "protocolMapper" : "oidc-audience-mapper"
  } ],
  "defaultClientScopes" : [ "roles", "basic-data" ]
}, {
  "id" : "c-has",
  "clientId" : "has-basic",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "attributes" : {
    "client.offline.session.max.lifespan" : "60"
  },
  "defaultClientScopes" : [ "roles", "basic" ],
  "optionalClientScopes" : [ "offline_access" ]
}, {
  "id" : "c-device",
  "clientId" : "device",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "defaultClientScopes" : [ "offline_access", "basic" ]
}, {
  "id" : "c-limited",
  "clientId" : "limited",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "attributes" : {
    "client.offline.session.max.lifespan" : "2592000"
  },
  "defaultClientScopes" : [ "offline_access", "basic" ]
}, {
  "id" : "c-own",
  "clientId" : "own-mapper",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "protocolMappers" : [ {
    "protocolMapper" : "oidc-sub-mapper"
  } ],
  "defaultClientScopes" : [ ]
}, {
  "id" : "c-internal",
  "clientId" : "realm-management",
  "bearerOnly" : false,
  "protocol" : "openid-connect",
  "defaultClientScopes" : [ ],
  "optionalClientScopes" : [ "offline_access" ]
}, {
  "id" : "c-bearer",
  "clientId" : "broker",
  "bearerOnly" : true,
  "protocol" : "openid-connect"
}, {
  "id" : "c-saml",
  "clientId" : "saml",
  "bearerOnly" : false,
  "protocol" : "saml"
}, {
  "id" : "c-last",
  "clientId" : "last",
  "bearerOnly" : false
} ]
EOF_CLIENTS
}

@test "the Job adds basic with its mapper, and gives it to every client that issues tokens without sub" {
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    sub_clients > "${d}/get_clients"
    run -0 sub_part "${d}"
    grep -qx 'client scope basic: added' <<<"${output}"
    [ "$(grep -o '"protocolMapper": "oidc-sub-mapper"' "${d}/bodies" | wc -l)" -eq 1 ]
    grep -q '^update default-default-client-scopes/s-basic ' "${d}/calls"
    [ "$(grep -o '^update clients/[^ ]*/default-client-scopes/[^ ]*' "${d}/calls")" = "$(printf '%s\n' \
        'update clients/c-old/default-client-scopes/s-basic' 'update clients/c-last/default-client-scopes/s-basic')" ]
}

@test "the Job changes nothing on a realm whose clients all have sub" {
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    sub_clients | sed 's/max.lifespan" : "60"/max.lifespan" : "2592000"/; s/"basic-data"/"basic"/; s/"clientId" : "last",/&\n  "defaultClientScopes" : [ "basic" ],/' > "${d}/get_clients"
    echo 's-basic,basic' > "${d}/get_client-scopes"
    echo 'oidc-sub-mapper' > "${d}/get_client-scopes_s-basic_protocol-mappers_models"
    echo 'basic' > "${d}/get_default-default-client-scopes"
    run -0 sub_part "${d}"
    grep -q '^get clients ' "${d}/calls"
    run ! grep -vE '^get ' "${d}/calls"
}

@test "the Job gives an existing basic without the sub mapper that mapper" {
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    sub_clients > "${d}/get_clients"
    echo 's-basic,basic' > "${d}/get_client-scopes"
    echo 'oidc-usersessionmodel-note-mapper' > "${d}/get_client-scopes_s-basic_protocol-mappers_models"
    run -0 sub_part "${d}"
    grep -q '^create client-scopes/s-basic/protocol-mappers/models ' "${d}/calls"
    run ! grep -q '^create client-scopes -r' "${d}/calls"
}

# --- offline sessions end (openspec gh-1410-keycloak-26, issue #1416) ---

@test "every client of the import that may issue offline tokens has the shorter maximum, but device" {
    [ "$(realm '[.clients[] | select(((.defaultClientScopes // []) + (.optionalClientScopes // [])) | index("offline_access"))
        | select(.attributes["client.offline.session.max.lifespan"] != "2592000") | .clientId]')" = '["device"]' ]
    [ "$(realm '[.clients[] | select(.attributes["client.offline.session.max.lifespan"])] | length')" -gt 3 ]
}

@test "an installation's own offline limits reach the import and the Job" {
    [ "$(jq -c '[.offlineSessionIdleTimeout, .offlineSessionMaxLifespan, (.clients[] | select(.clientId == "scorpio") | .attributes["client.offline.session.max.lifespan"])]' \
        "${BATS_FILE_TMPDIR}/custom-realm.json")" = '[864000,7776000,"86400"]' ]
    script=$(jq -r '.spec.template.spec.containers[0].args | join("\n")' "${BATS_FILE_TMPDIR}/custom-job.json")
    grep -qF -- '-s offlineSessionMaxLifespan=7776000' <<<"${script}"
    grep -qx 'OFFLINE_MAX=86400' <<<"${script}"
}

@test "the Job sets the offline maximum only where it differs, and not at device" {
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    sub_clients > "${d}/get_clients"
    run -0 sub_part "${d}"
    [ "$(grep 'client.offline.session.max.lifespan' "${d}/calls")" = \
        'update clients/c-has -r iff -s attributes."client.offline.session.max.lifespan"=2592000' ]
}

@test "the Job fails and names the clients when they still lack sub or the limit after the run" {
    d="${BATS_TEST_TMPDIR}/kc"
    mkdir -p "${d}"
    sub_clients > "${d}/get_clients"
    touch "${d}/stuck"
    run -1 sub_part "${d}"
    grep -qx 'client last: its tokens lack sub' <<<"${output}"
    grep -qx 'client has-basic: its offline sessions do not end after 2592000 seconds' <<<"${output}"
    grep -q '^ERROR realm iff: these clients are not as configured after the run' <<<"${output}"
    run ! grep -q 'checked' <<<"${output}"
}

@test "the Job fails when the second read of the clients fails or lists none" {
    for how in empty down; do
        d="${BATS_TEST_TMPDIR}/${how}"
        mkdir -p "${d}"
        sub_clients > "${d}/get_clients"
        touch "${d}/${how}"
        run ! sub_part "${d}"
        run ! grep -q 'checked' <<<"${output}"
    done
}
