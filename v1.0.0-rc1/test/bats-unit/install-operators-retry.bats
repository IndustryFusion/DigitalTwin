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
# helm/install_operators.sh installs the EMQX operator in a retry loop: a
# failing helm call is tried again, up to 10 attempts with a pause in between,
# and the install fails only when every attempt failed (gh-1014). The whole
# script runs here, online and offline, against stubs for kubectl, wget, git,
# yq, sleep and helm; the helm stub fails the EMQX operator a given number of
# times.

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."

setup() {
    T="${BATS_TEST_TMPDIR}/tree"
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${T}/helm/airgap-deployment" "${T}/FlinkSqlServicesOperator/kubernetes" "${BIN}"
    cp "${REPO}/helm/install_operators.sh" "${REPO}/helm/env.sh" "${T}/helm/"
    touch "${T}/.env" "${T}/helm/common.yaml" "${T}/helm/flink-operator-values.yaml"
    for dir in postgres-operator emqx-operator Reloader flink-kubernetes-operator; do
        mkdir -p "${T}/helm/airgap-deployment/${dir}"
    done
    : > "${LOG}"

    for cmd in kubectl wget yq; do
        printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "${cmd}" "${LOG}" > "${BIN}/${cmd}"
    done
    printf '#!/bin/sh\necho "sleep $*" >> "%s"\n' "${LOG}" > "${BIN}/sleep"
    # git clone makes the directory the script then changes into.
    cat > "${BIN}/git" <<EOF
#!/bin/sh
echo "git \$*" >> "${LOG}"
if [ "\$1" = clone ]; then
    for last; do :; done
    mkdir -p "\$(basename "\${last}" .git)"
fi
EOF
    # helm fails the EMQX operator install (upgrade --install emqx-operator)
    # the first \$EMQX_FAILS times, every other call succeeds.
    cat > "${BIN}/helm" <<EOF
#!/bin/sh
echo "helm \$*" >> "${LOG}"
case "\$*" in
    *"upgrade --install"*emqx-operator*)
        n=\$(cat "${BATS_TEST_TMPDIR}/emqx" 2>/dev/null || echo 0)
        n=\$((n + 1))
        echo "\$n" > "${BATS_TEST_TMPDIR}/emqx"
        if [ "\$n" -le "\${EMQX_FAILS:-0}" ]; then
            echo "Error: chart repository answered 503" >&2
            exit 1
        fi ;;
esac
EOF
    chmod +x "${BIN}"/*
}

install_operators() {
    run env PATH="${BIN}:${PATH}" OFFLINE="${OFFLINE:-false}" EMQX_FAILS="${EMQX_FAILS:-0}" \
        bash -c "cd '${T}/helm' && bash install_operators.sh"
}

emqx_attempts() {
    cat "${BATS_TEST_TMPDIR}/emqx" 2>/dev/null || echo 0
}

@test "the EMQX operator installs at the first attempt when helm succeeds" {
    EMQX_FAILS=0 install_operators
    [ "$status" -eq 0 ]
    [ "$(emqx_attempts)" -eq 1 ]
    # the rest of the script ran too
    grep -q "flink-kubernetes-operator" "${LOG}"
}

@test "a failing EMQX operator install is retried until it succeeds" {
    EMQX_FAILS=3 install_operators
    echo "$output"
    [ "$status" -eq 0 ]
    [ "$(emqx_attempts)" -eq 4 ]
    # a pause between attempts, none after the last
    [ "$(grep -c '^sleep 10$' "${LOG}")" -eq 3 ]
    grep -q "Reloader\|reloader" "${LOG}"
}

@test "the install fails after 10 failed attempts and installs nothing after it" {
    EMQX_FAILS=100 install_operators
    [ "$status" -ne 0 ]
    [ "$(emqx_attempts)" -eq 10 ]
    [ "$(grep -c '^sleep 10$' "${LOG}")" -eq 9 ]
    [[ "$output" == *"EMQX operator failed in all 10 attempts"* ]]
    [ "$(grep -c reloader "${LOG}")" -eq 0 ]
}

@test "a failing helm repo add or update counts as a failed attempt" {
    # helm repo add fails the first two times
    cat > "${BIN}/helm" <<EOF
#!/bin/sh
echo "helm \$*" >> "${LOG}"
case "\$*" in
    "repo add emqx"*)
        n=\$(cat "${BATS_TEST_TMPDIR}/repo" 2>/dev/null || echo 0)
        n=\$((n + 1))
        echo "\$n" > "${BATS_TEST_TMPDIR}/repo"
        if [ "\$n" -le 2 ]; then exit 1; fi ;;
    *"upgrade --install"*emqx-operator*)
        n=\$(cat "${BATS_TEST_TMPDIR}/emqx" 2>/dev/null || echo 0)
        echo "\$((n + 1))" > "${BATS_TEST_TMPDIR}/emqx" ;;
esac
EOF
    install_operators
    [ "$status" -eq 0 ]
    [ "$(cat "${BATS_TEST_TMPDIR}/repo")" -eq 3 ]
    [ "$(emqx_attempts)" -eq 1 ]
}

@test "offline, a failing EMQX operator install is retried until it succeeds" {
    OFFLINE=true EMQX_FAILS=2 install_operators
    echo "$output"
    [ "$status" -eq 0 ]
    [ "$(emqx_attempts)" -eq 3 ]
    grep -q "emqx-operator ./deploy/charts/emqx-operator" "${LOG}"
}

@test "offline, the install fails after 10 failed attempts" {
    OFFLINE=true EMQX_FAILS=100 install_operators
    [ "$status" -ne 0 ]
    [ "$(emqx_attempts)" -eq 10 ]
}

@test "for Keycloak's upgrade only its operator is installed" {
    run bash -c "cd '${T}/helm' && PATH='${BIN}:${PATH}' bash ./install_operators.sh keycloak"
    [ "${status}" -eq 0 ]
    grep -q 'kubernetes/kubernetes.yml' "${LOG}"
    grep -q 'keycloaksamlclients' "${LOG}"
    run ! grep -qE '^helm|strimzi|cert-manager' "${LOG}"
    run bash -c "cd '${T}/helm' && PATH='${BIN}:${PATH}' bash ./install_operators.sh strimzi"
    [ "${status}" -eq 2 ]
}
