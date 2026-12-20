#!/usr/bin/env bats
# run --separate-stderr sets stderr
# shellcheck disable=SC2154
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
# The issuer probe of test-keycloak (issuer.bash), with a kubectl that answers
# what a probe pod may print: nothing, the document mixed with kubectl's messages,
# or a document that names a forged host.

bats_require_minimum_version 1.5.0

setup() {
    export NAMESPACE=iff REALM=iff ISSUER_PAUSE=0 ISSUER_ATTEMPTS=3
    BIN="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BIN}"
    export ANSWERS="${BATS_TEST_TMPDIR}/answers" CALLS="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${ANSWERS}"
    : > "${CALLS}"
    # kubectl: the n-th call prints answers/<n>, or nothing when there is none
    cat > "${BIN}/kubectl" <<'STUB'
#!/bin/sh
echo "$*" >> "${CALLS}"
n=$(wc -l < "${CALLS}")
[ -f "${ANSWERS}/${n}" ] && cat "${ANSWERS}/${n}"
exit 0
STUB
    chmod +x "${BIN}/kubectl"
    PATH="${BIN}:${PATH}"
    load "${BATS_TEST_DIRNAME}/../bats/test-keycloak/issuer.bash"
}

doc() {  # doc <issuer>: Keycloak's discovery document, shortened
    printf '{"issuer":"%s","authorization_endpoint":"%s/protocol/openid-connect/auth"}\n' "$1" "$1"
}

@test "an answer with the issuer gives it, after one probe that asks past the ingress with the headers" {
    doc https://keycloak.local/auth/realms/iff > "${ANSWERS}/1"
    run issuer 'Host: keycloak.local' 'X-Forwarded-Proto: https'
    [ "${status}" -eq 0 ]
    [ "${output}" = https://keycloak.local/auth/realms/iff ]
    [ "$(wc -l < "${CALLS}")" -eq 1 ]
    grep -q -- "-H Host: keycloak.local -H X-Forwarded-Proto: https http://keycloak-service:8080/auth/realms/iff/.well-known/openid-configuration" "${CALLS}"
}

@test "an empty answer is probed again, and the next answer's issuer counts" {
    doc https://keycloak.local/auth/realms/iff > "${ANSWERS}/2"
    run --separate-stderr issuer 'Host: keycloak.local'
    [ "${status}" -eq 0 ]
    [ "${output}" = https://keycloak.local/auth/realms/iff ]
    [ "$(wc -l < "${CALLS}")" -eq 2 ]
    [[ "${stderr}" == *"no issuer in the answer of probe 1"* ]]
}

@test "the document mixed with kubectl's messages about the pod still gives its issuer" {
    { echo 'If you don'"'"'t see a command prompt, try pressing enter.'; doc http://keycloak.local/auth/realms/iff; echo 'pod "issuer-123" deleted'; } > "${ANSWERS}/1"
    run issuer 'Host: keycloak.local'
    [ "${status}" -eq 0 ]
    [ "${output}" = http://keycloak.local/auth/realms/iff ]
    [ "$(wc -l < "${CALLS}")" -eq 1 ]
}

@test "a forged host is given at once and not probed again, and expect_issuer names it" {
    doc https://evil.example/auth/realms/iff > "${ANSWERS}/1"
    doc https://keycloak.local/auth/realms/iff > "${ANSWERS}/2"
    run issuer 'Host: keycloak.local' 'X-Forwarded-Host: evil.example'
    [ "${output}" = https://evil.example/auth/realms/iff ]
    [ "$(wc -l < "${CALLS}")" -eq 1 ]
    : > "${CALLS}"
    run --separate-stderr expect_issuer https://keycloak.local/auth/realms/iff 'Host: keycloak.local' 'X-Forwarded-Host: evil.example'
    [ "${status}" -eq 1 ]
    [[ "${stderr}" == *"https://evil.example/auth/realms/iff, expected https://keycloak.local/auth/realms/iff"* ]]
}

@test "no issuer in any answer fails after ISSUER_ATTEMPTS probes, and expect_issuer says so" {
    echo 'error: timed out waiting for the condition' > "${ANSWERS}/1"
    run issuer 'Host: keycloak.local'
    [ "${status}" -eq 1 ]
    [ "$(wc -l < "${CALLS}")" -eq 3 ]
    : > "${CALLS}"
    run --separate-stderr expect_issuer https://keycloak.local/auth/realms/iff 'Host: keycloak.local'
    [ "${status}" -eq 1 ]
    [[ "${stderr}" == *"(no answer), expected"* ]]
}

@test "a matching issuer passes expect_issuer" {
    doc https://keycloak.local/auth/realms/iff > "${ANSWERS}/1"
    run expect_issuer https://keycloak.local/auth/realms/iff 'Host: keycloak.local'
    [ "${status}" -eq 0 ]
}

@test "test-keycloak's issuer test uses this probe for all three cases, the forged host included" {
    f="${BATS_TEST_DIRNAME}/../bats/test-keycloak/test-keycloak-xana-identity.bats"
    body=$(sed -n "/the issuer follows the ingress' scheme/,/^}/p" "${f}")
    grep -q "load issuer" <<<"${body}"
    [ "$(grep -c '^ *expect_issuer ' <<<"${body}")" -eq 3 ]
    grep -q "X-Forwarded-Host: evil.example" <<<"${body}"
    run ! grep -q "kubectl" <<<"${body}"
}
