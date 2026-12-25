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
# What users may do with their own account (openspec helm/keycloak-account-console,
# gh-1496): the realm import, the value keycloak.account.secondFactors, the theme of the
# account console, and the part of the Job keycloak-xana-identity that sets the same on an
# existing realm, run against a small stand-in for Keycloak that keeps its state.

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
    export HELMFILE="${helmfile}"
    if [ -n "${helmfile}" ]; then
        (cd "${ROOT}/helm" && "${helmfile}" -l app=keycloak template 2>/dev/null) > "${BATS_FILE_TMPDIR}/default.yaml"
        (cd "${ROOT}/helm" && "${helmfile}" -l app=keycloak template \
            --set 'keycloak.account.secondFactors={CONFIGURE_TOTP}' 2>/dev/null) > "${BATS_FILE_TMPDIR}/totp.yaml"
    fi
}

setup() {
    [ -s "${BATS_FILE_TMPDIR}/default.yaml" ] || skip "no helmfile 0.x (set RENDER_HELMFILE)"
}

realm() {  # realm <default|totp> <jq filter on the imported realm>
    yq -o json -I0 'select(.kind == "KeycloakRealmImport") | .spec.realm' < "${BATS_FILE_TMPDIR}/$1.yaml" | jq -c "$2"
}

@test "the import's user profile lets only administrators edit the four attributes, and users see them" {
    profile=$(realm default '.components["org.keycloak.userprofile.UserProfileProvider"][0].config["kc.user.profile.config"][0] | fromjson')
    [ "$(jq -c '[.attributes[] | {(.name): .permissions}] | add' <<<"${profile}")" \
        = '{"username":{"edit":["admin"],"view":["admin","user"]},"email":{"edit":["admin"],"view":["admin","user"]},"firstName":{"edit":["admin"],"view":["admin","user"]},"lastName":{"edit":["admin"],"view":["admin","user"]}}' ]
}

@test "the import names both account clients, and the console's token carries view-profile and nothing else" {
    [ "$(realm default '[.clients[].clientId] | map(select(startswith("account"))) | sort')" = '["account","account-console"]' ]
    console=$(realm default '.clients[] | select(.clientId == "account-console")')
    [ "$(jq -c '[.fullScopeAllowed, .publicClient, .directAccessGrantsEnabled, .attributes["pkce.code.challenge.method"]]' <<<"${console}")" = '[false,true,false,"S256"]' ]
    [ "$(jq -c '.defaultClientScopes | sort' <<<"${console}")" = '["basic","profile","roles"]' ]
    [ "$(jq -c '[.protocolMappers[] | select(.protocolMapper == "oidc-hardcoded-role-mapper") | .config.role]' <<<"${console}")" = '["account.view-profile"]' ]
    [ "$(realm default '.clientScopeMappings.account')" = '[{"client":"account-console","roles":["view-profile"]}]' ]
}

@test "no user and no default of the import holds manage-account, but the service accounts" {
    [ "$(realm default '.clients[] | select(.clientId == "account") | .defaultRoles')" = '["view-profile"]' ]
    [ "$(realm default '[.users[] | select(.clientRoles.account // [] | index("manage-account")) | .username | select(startswith("service-account-") | not)]')" = '[]' ]
}

@test "by default the import allows no second factor, no passkey, no linked account and no deletion" {
    [ "$(realm default '[.requiredActions[] | select(.enabled) | .alias] | sort')" \
        = '["UPDATE_PASSWORD","UPDATE_PROFILE","VERIFY_EMAIL","VERIFY_PROFILE","update_user_locale"]' ]
}

@test "the import allows exactly the second factors an installation lists, and their removal" {
    [ "$(realm totp '[.requiredActions[] | select(.enabled) | .alias] | sort')" \
        = '["CONFIGURE_TOTP","UPDATE_PASSWORD","UPDATE_PROFILE","VERIFY_EMAIL","VERIFY_PROFILE","delete_credential","update_user_locale"]' ]
}

@test "a name that is no second factor fails the rendering, naming the value" {
    run bash -c "cd '${ROOT}/helm' && '${HELMFILE}' -l app=keycloak template --set 'keycloak.account.secondFactors={TOTP}' 2>&1 > /dev/null"
    [ "${status}" -ne 0 ]
    grep -q 'keycloak.account.secondFactors: "TOTP" is not one of CONFIGURE_TOTP' <<<"${output}"
}

@test "the account theme builds on Keycloak's console, with a logo it has and a menu of two pages" {
    theme="${ROOT}/Keycloak/themes/theme/fusion/account"
    grep -qx 'parent=keycloak.v3' "${theme}/theme.properties"
    logo=$(sed -n 's/^logo=//p' "${theme}/theme.properties")
    [ -s "${theme}/resources${logo}" ]
    # the console's header is dark
    grep -q '<svg fill="#ffffff"' "${theme}/resources${logo}"
    [ "$(jq -c '[.. | .path? // empty]' "${theme}/resources/content.json")" = '["","account-security/signing-in"]' ]
}

# --- the Job on an existing realm ---

keycloak_defaults() {  # keycloak_defaults <dir>: a realm as Keycloak makes it, with an attribute of the installation
    mkdir -p "$1"
    cat > "$1/profile" <<'EOF_PROFILE'
{
  "attributes" : [ {
    "name" : "username",
    "permissions" : {
      "view" : [ "admin", "user" ],
      "edit" : [ "admin", "user" ]
    },
    "multivalued" : false
  }, {
    "name" : "email",
    "permissions" : {
      "edit" : [ "user" ],
      "view" : [ "admin", "user" ]
    }
  }, {
    "name" : "firstName",
    "permissions" : {
      "view" : [ "admin", "user" ],
      "edit" : [ "admin", "user" ]
    }
  }, {
    "name" : "lastName",
    "permissions" : {
      "view" : [ "admin", "user" ],
      "edit" : [ "admin", "user" ]
    }
  }, {
    "name" : "shift",
    "displayName" : "Shift \\ \"team\"",
    "permissions" : {
      "view" : [ "admin", "user" ],
      "edit" : [ "admin", "user" ]
    }
  } ],
  "unmanagedAttributePolicy" : "ADMIN_VIEW"
}
EOF_PROFILE
    printf 'basic\n' > "$1/console-scopes"
    printf 'manage-account\nview-groups\n' > "$1/console-roles"
    printf 'view-profile\nmanage-account\n' > "$1/default-roles"
    mkdir -p "$1/actions"
    for a in CONFIGURE_TOTP CONFIGURE_RECOVERY_AUTHN_CODES webauthn-register webauthn-register-passwordless delete_credential idp_link; do
        echo true > "$1/actions/${a}"
    done
    echo false > "$1/actions/delete_account"
}

# shellcheck disable=SC2016 # the Job's script is matched literally
account_part() {  # account_part <default|totp> <dir>: runs the Job's part for the own account
    {
        cat <<'EOF_STUB'
set -e
REALM=iff; DEFAULT_ROLE=default-roles-iff
client_id() { case "$1" in account) echo acc ;; account-console) echo con ;; esac; }
scope_id() { echo "s-$1"; }
set_mapper() { cat > "$D/mapper"; }
without() { grep -vx "$2" "$1" > "$1.new" || true; mv "$1.new" "$1"; }
kc() {
    case "$1 $2" in
        "get "*) ;;
        *) echo "$*" >> "$D/changes"; [ ! -f "$D/deaf" ] || { cat > /dev/null < /dev/null; return 0; } ;;
    esac
    case "$1 $2" in
        "get users/profile") cat "$D/profile" ;;
        "update users/profile") cat > "$D/profile" ;;
        "get clients/con/default-client-scopes") cat "$D/console-scopes" ;;
        "update clients/con/default-client-scopes/"*) echo "${2##*/s-}" >> "$D/console-scopes" ;;
        "get clients/con/scope-mappings/clients/acc") cat "$D/console-roles" ;;
        "create clients/con/scope-mappings/clients/acc") sed 's/.*"name": "\([^"]*\)".*/\1/' >> "$D/console-roles" ;;
        "delete clients/con/scope-mappings/clients/acc") without "$D/console-roles" "$(sed 's/.*"name": "\([^"]*\)".*/\1/')" ;;
        "get clients/acc/roles/"*) echo "{\"name\": \"${2##*/}\"}" ;;
        "get roles/default-roles-iff/composites/clients/acc") cat "$D/default-roles" ;;
        "remove-roles -r") without "$D/default-roles" manage-account ;;
        "get authentication/required-actions") echo UPDATE_PASSWORD,true; for a in "$D"/actions/*; do echo "${a##*/},$(cat "$a")"; done ;;
        "create authentication/register-required-action") echo true > "$D/actions/${6#providerId=}" ;;
        "update authentication/required-actions/"*) [ -f "$D/actions/${2##*/}" ] || { echo "Resource not found: $2" >&2; return 1; }
            [ -f "$D/stuck" ] || echo "${6#enabled=}" > "$D/actions/${2##*/}" ;;
        *) echo "unexpected: $*" >&2; return 1 ;;
    esac
}
EOF_STUB
        yq -o json -I0 'select(.kind == "Job" and .metadata.name == "keycloak-xana-identity")' < "${BATS_FILE_TMPDIR}/$1.yaml" \
            | jq -r '.spec.template.spec.containers[0].args | join("\n")' \
            | sed -n '/^own_profile() {/,/^echo "realm ${REALM}: users change only their password/p'
    } > "$2/script"
    D=$2 sh "$2/script"
}

enabled() {  # enabled <dir>: the actions that are on
    (cd "$1/actions" && grep -lx true ./* | sed 's|^\./||' | sort | paste -sd' ') || true
}

@test "the Job gives a realm with Keycloak's defaults the same, and a second run changes nothing" {
    d="${BATS_TEST_TMPDIR}/kc"
    keycloak_defaults "${d}"
    run -0 account_part default "${d}"
    [ "$(jq -c '[.attributes[] | .permissions.edit]' "${d}/profile")" = '[["admin"],["admin"],["admin"],["admin"],["admin","user"]]' ]
    # nothing else of the profile changes
    keycloak_defaults "${BATS_TEST_TMPDIR}/before"
    strip='del(.attributes[].permissions.edit)'
    [ "$(jq -S -c "${strip}" "${d}/profile")" = "$(jq -S -c "${strip}" "${BATS_TEST_TMPDIR}/before/profile")" ]
    [ "$(sort "${d}/console-scopes" | paste -sd' ')" = "basic profile roles" ]
    [ "$(cat "${d}/console-roles")" = view-profile ]
    [ "$(cat "${d}/default-roles")" = view-profile ]
    [ -z "$(enabled "${d}")" ]
    grep -q '"role": "account.view-profile"' "${d}/mapper"
    grep -qx 'realm iff: users change only their password, checked' <<<"${output}"
    rm "${d}/changes"
    run -0 account_part default "${d}"
    [ ! -e "${d}/changes" ]
}

@test "the Job allows exactly the second factors an installation lists" {
    d="${BATS_TEST_TMPDIR}/kc"
    keycloak_defaults "${d}"
    run -0 account_part totp "${d}"
    [ "$(enabled "${d}")" = "CONFIGURE_TOTP delete_credential" ]
    # also after an upgrade without them
    run -0 account_part default "${d}"
    [ -z "$(enabled "${d}")" ]
    run -0 account_part totp "${d}"
    [ "$(enabled "${d}")" = "CONFIGURE_TOTP delete_credential" ]
    grep -qx 'realm iff: users change only their password and set up CONFIGURE_TOTP, checked' <<<"${output}"
}

@test "a realm that began with Keycloak 25 lacks an action: the Job goes on, and registers it only when listed" {
    d="${BATS_TEST_TMPDIR}/kc"
    keycloak_defaults "${d}"
    rm "${d}/actions/CONFIGURE_RECOVERY_AUTHN_CODES" "${d}/actions/CONFIGURE_TOTP"
    run -0 account_part default "${d}"
    [ -z "$(enabled "${d}")" ]
    [ ! -e "${d}/actions/CONFIGURE_TOTP" ]
    run -0 account_part totp "${d}"
    [ "$(enabled "${d}")" = "CONFIGURE_TOTP delete_credential" ]
    [ ! -e "${d}/actions/CONFIGURE_RECOVERY_AUTHN_CODES" ]
}

@test "the Job fails when Keycloak did not take the changes" {
    d="${BATS_TEST_TMPDIR}/kc"
    keycloak_defaults "${d}"
    touch "${d}/deaf"
    run ! account_part default "${d}"
    grep -q '^ERROR realm iff: users could change more of their account than their password' <<<"${output}"
    run ! grep -q ', checked' <<<"${output}"
    # also when only the second factors stayed as they were
    d="${BATS_TEST_TMPDIR}/kc2"
    keycloak_defaults "${d}"
    touch "${d}/stuck"
    run ! account_part default "${d}"
    grep -q 'not what is configured: CONFIGURE_RECOVERY_AUTHN_CODES CONFIGURE_TOTP delete_credential idp_link webauthn-register' <<<"${output}"
}
