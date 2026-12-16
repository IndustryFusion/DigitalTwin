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
# The upgrade to Keycloak 26 (openspec gh-1410-keycloak-26): one version for the
# server and the operator, its resource definitions online and offline, the
# Keycloak resource, the scope XANA's user management needs, the theme's paths,
# and the refusals of helm/keycloak-db.sh.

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
    fi
}

object() {  # object <kind> <name> <jq filter>
    [ -s "${RENDERED}" ] || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    yq -o json -I0 "select(.kind == \"$1\" and .metadata.name == \"$2\")" < "${RENDERED}" | jq -c "$3"
}

crds() {
    sed -n 's/^export KEYCLOAK_CRDS="\(.*\)"$/\1/p' "${ROOT}/helm/env.sh"
}

@test "the Keycloak server and operator have the same version" {
    operator=$(sed -n 's/^export KEYCLOAK_VERSION=//p' "${ROOT}/helm/env.sh")
    server=$(sed -n 's/^ARG KEYCLOAK_VERSION="\(.*\)"$/\1/p' "${ROOT}/Keycloak/Dockerfile")
    [[ "${operator}" =~ ^26\.8\.[0-9]+$ ]]
    [ "${operator}" = "${server}" ]
}

# shellcheck disable=SC2016 # the scripts are matched literally
@test "the operators are installed, removed and prepared offline with the same resource definitions" {
    [ "$(crds)" = "keycloaks keycloakrealmimports keycloakoidcclients keycloaksamlclients" ]
    for f in helm/install_operators.sh helm/uninstall_operators.sh; do
        # online and offline
        [ "$(grep -cF 'for crd in ${KEYCLOAK_CRDS}; do' "${ROOT}/${f}")" -eq 2 ]
        # none is named beside the list
        run ! grep -qE 'keycloak[a-z]+\.k8s\.keycloak\.org-v1\.yml' "${ROOT}/${f}"
    done
    [ "$(grep -cF 'for crd in ${KEYCLOAK_CRDS}; do' "${ROOT}/helm/airgap-deployment/prepare-airgap.bash")" -eq 1 ]
    run ! grep -E 'no-clobber.*keycloak' "${ROOT}/helm/airgap-deployment/prepare-airgap.bash"
}

@test "Keycloak trusts the ingress' forwarded headers, so an https issuer stays https" {
    [ "$(object Keycloak keycloak .spec.proxy)" = '{"headers":"xforwarded"}' ]
    [ "$(object Keycloak keycloak .spec.hostname)" = '{"hostname":"keycloak.local"}' ]
}

@test "the Keycloak resource has none of the options and features that 26 removed or deprecated" {
    [ "$(object Keycloak keycloak '[.spec.additionalOptions[].name]')" = '["http-relative-path","http-management-relative-path"]' ]
    [ "$(object Keycloak keycloak .spec.features)" = '{"enabled":["scripts"]}' ]
}

@test "the operator gets its admin Secret by name, with the credentials of keycloak-initial-admin" {
    # without it the operator wants to create keycloak-initial-admin itself, and stops
    [ "$(object Keycloak keycloak .spec.bootstrapAdmin)" = '{"user":{"secret":"keycloak-bootstrap-admin"}}' ]
    [ "$(object Secret keycloak-bootstrap-admin .data)" = "$(object Secret keycloak-initial-admin .data)" ]
    [ "$(object Secret keycloak-bootstrap-admin '.data | keys')" = '["password","username"]' ]
}

@test "the server builds itself with the resource's options instead of refusing them" {
    [ "$(object Keycloak keycloak .spec.startOptimized)" = false ]
}

@test "both Keycloak resources use the API version the operator stores" {
    [ "$(object Keycloak keycloak .apiVersion)" = '"k8s.keycloak.org/v2beta1"' ]
    [ "$(object KeycloakRealmImport iff-keycloak-realm-import .apiVersion)" = '"k8s.keycloak.org/v2beta1"' ]
}

@test "the import declares the scope kc-admin-api and gives it to xana-user-admin alone" {
    [ "$(object KeycloakRealmImport iff-keycloak-realm-import \
        '[.spec.realm.clientScopes[] | select(.name == "kc-admin-api") | .protocolMappers[].protocolMapper]')" = '["oidc-admin-api-audience-mapper"]' ]
    [ "$(object KeycloakRealmImport iff-keycloak-realm-import \
        '[.spec.realm.clients[] | select((.defaultClientScopes // []) + (.optionalClientScopes // []) | index("kc-admin-api")) | .clientId]')" = '["xana-user-admin"]' ]
}

# shellcheck disable=SC2016 # the Job's script is matched literally
@test "the Job waits for the new server, and gives xana-user-admin the scope kc-admin-api" {
    script=$(object Job keycloak-xana-identity '.spec.template.spec.containers[0].args | join("\n")' | jq -r .)
    grep -qE '^until KC_CLI_PASSWORD=' <<<"${script}"
    grep -qE -- '--user "\$\{ADMIN_USER\}" > /dev/null 2>&1 && new_server; do$' <<<"${script}"
    grep -qF 'kc update "clients/${id}/default-client-scopes/$(scope_id kc-admin-api)"' <<<"${script}"
    # helm waits longer than the Job's 10 minutes for the new server
    [ "$(yq '.releases[] | select(.name == "keycloak") | .timeout' < "${ROOT}/helm/helmfile.yaml" 2>/dev/null || sed -n '/^- name: keycloak$/,/^- name/s/^  timeout: //p' "${ROOT}/helm/helmfile.yaml")" -gt 900 ]
}

@test "the theme fusion names the paths of Keycloak 26" {
    for page in login account; do
        styles=$(sed -n 's/^stylesCommon=//p' "${ROOT}/Keycloak/themes/theme/fusion/${page}/theme.properties")
        [ "${styles}" = "vendor/patternfly-v3/css/patternfly.min.css vendor/patternfly-v3/css/patternfly-additions.min.css" ]
    done
    run ! grep -rq 'node_modules/' "${ROOT}/Keycloak/themes/theme" --include=theme.properties
}

db_stub() {  # a kubectl that records its calls; $D/running makes a Keycloak pod, $D/fail names what fails
    D="${BATS_TEST_TMPDIR}"
    mkdir -p "${D}/bin"
    cat > "${D}/bin/kubectl" <<'EOF_STUB'
#!/bin/bash
echo "$*" >> "${D}/calls"
# kubectl waits for ever when the command in the pod ends before it has read all of stdin
if [[ "$*" == *"exec -i"* ]]; then trap '[ -z "$(head -c 1)" ] || { echo "kubectl would hang: $*" >&2; kill -9 $$; }' EXIT; fi
if [ -f "${D}/fail" ] && [[ "$*" == *"$(cat "${D}/fail")"* ]]; then exit 1; fi
case "$*" in
    *spilo-role=master*) echo pod/acid-cluster-0 ;;
    *app=keycloak*) [ ! -f "${D}/running" ] || echo pod/keycloak-0 ;;
    *pg_dump*) echo a-dump ;;
    *pg_get_userbyid*) echo kcuser ;;
    # pg_restore reads the beginning of the dump only; what the script adds reads the rest
    *pg_restore*) head -c 10 > /dev/null; [[ "$*" != *"cat > /dev/null"* ]] || cat > /dev/null ;;
esac
EOF_STUB
    chmod +x "${D}/bin/kubectl"
    export D PATH="${D}/bin:${PATH}"
}

@test "keycloak-db.sh writes a dump only its owner can read, and never over a file" {
    db_stub
    # a directory whose default ACL overrides the umask
    ! command -v setfacl > /dev/null || setfacl -d -m g::rwx,o::r-x "${D}" || true
    run -0 bash "${ROOT}/helm/keycloak-db.sh" dump "${D}/kc.dump"
    [ "$(stat -c %a "${D}/kc.dump")" = 600 ]
    run -1 bash "${ROOT}/helm/keycloak-db.sh" dump "${D}/kc.dump"
    grep -q 'never overwritten' <<<"${output}"
}

@test "keycloak-db.sh leaves no file when the dump fails" {
    db_stub
    echo pg_dump > "${D}/fail"
    run ! bash "${ROOT}/helm/keycloak-db.sh" dump "${D}/kc.dump"
    [ ! -e "${D}/kc.dump" ]
    [ ! -e "${D}/kc.dump.part" ]
}

@test "keycloak-db.sh does not restore while Keycloak runs, and says how to stop it" {
    db_stub
    echo a-dump > "${D}/kc.dump"
    touch "${D}/running"
    run -1 bash "${ROOT}/helm/keycloak-db.sh" restore "${D}/kc.dump"
    grep -q 'Keycloak runs (pod/keycloak-0); nothing was changed' <<<"${output}"
    grep -q 'patch keycloak keycloak' <<<"${output}"
    run ! grep -qE 'create|alter|drop' "${D}/calls"
}

@test "keycloak-db.sh keeps the database when the dump cannot be loaded" {
    db_stub
    echo a-dump > "${D}/kc.dump"
    echo '--exit-on-error' > "${D}/fail"
    run -1 bash "${ROOT}/helm/keycloak-db.sh" restore "${D}/kc.dump"
    grep -q 'the database keycloakdb is unchanged' <<<"${output}"
    grep -q 'drop database "keycloakdb_new_' "${D}/calls"
    run ! grep -q 'alter database' "${D}/calls"
}

@test "keycloak-db.sh reads a dump to its end, or kubectl would wait for ever, and loads what a new database has already" {
    db_stub
    # larger than any buffer on the way: the dump of a platform in use, not of a new one
    head -c 3000000 /dev/zero > "${D}/kc.dump"
    run -0 timeout 30 bash "${ROOT}/helm/keycloak-db.sh" restore "${D}/kc.dump"
    [ "$(grep -c 'pg_restore' "${D}/calls")" -eq 2 ]
    # a dump may hold the schema public, which every new database has
    grep -q -- '--clean --if-exists --exit-on-error' "${D}/calls"
    # and the dump is checked whole, not only its table of contents
    run ! grep -q -- '--list' "${D}/calls"
}

@test "keycloak-db.sh swaps the databases in one transaction and keeps the old one" {
    db_stub
    echo a-dump > "${D}/kc.dump"
    run -0 bash "${ROOT}/helm/keycloak-db.sh" restore "${D}/kc.dump"
    grep -qE 'begin; alter database "keycloakdb" rename to "keycloakdb_before_[0-9]+"; alter database "keycloakdb_new_[0-9]+" rename to "keycloakdb"; commit' "${D}/calls"
    run ! grep -q 'drop database' "${D}/calls"
}
