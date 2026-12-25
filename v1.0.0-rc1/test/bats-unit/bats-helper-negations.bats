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
# In bash, a pipeline negated with `!` never triggers `set -e`: a check like
# `! cmp -s a b` only fails a function or a bats test when it is the last
# command there. shellcheck's SC2314 finds it in a test body, not in a helper
# (gh-1339).

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."
DEPLOY_SUITE="${REPO}/semantic-model/shacl2flink/tests/bats/test-shacl-flink-deploy/test-shacl-flink-deploy.bats"

setup() {
    # The deploy suite's changed_package as it is written there; it runs on a K8s cluster only
    eval "$(sed -n '/^changed_package() {$/,/^}$/p' "${DEPLOY_SUITE}")"
    E2E_KMS="${BATS_TEST_TMPDIR}/kms"
    mkdir -p "${E2E_KMS}"
    cp "${REPO}/semantic-model/shacl2flink/tests/e2e-kms/shacl.ttl" "${REPO}/semantic-model/shacl2flink/tests/e2e-kms/knowledge.ttl" "${E2E_KMS}"
}

# bare_negations <file>: `! cmd` lines followed by another command of the same block;
# the body of a here-document is text, not commands, and is skipped
bare_negations() {
    awk '
        function report() { printf "%s:%d: %s\n", FILENAME, line, text }
        FNR == 1 { pending = 0; continued = 0; heredoc = "" }
        heredoc != "" { if ($0 ~ ("^[[:space:]]*" heredoc "[[:space:]]*$")) heredoc = ""; next }
        match($0, /(^|[^<])<<-?[[:space:]]*[\047"]?[A-Za-z_][A-Za-z_0-9]*/) {
            heredoc = substr($0, RSTART, RLENGTH); sub(/^[^<]*<<-?[[:space:]]*[\047"]?/, "", heredoc)
        }
        continued { continued = ($0 ~ /[\\|]$/); next }
        /^[[:space:]]*(#|$)/ { next }
        pending && /^[[:space:]]*}[[:space:]]*$/ { pending = 0; next }
        pending { report(); pending = 0 }
        /^[[:space:]]*![[:space:]]/ && !/\|\|/ {
            pending = 1; line = FNR; text = $0; sub(/^[[:space:]]+/, "", text)
            continued = ($0 ~ /[\\|]$/)
        }
    ' "$@"
}

@test "changed_package allows two cartridges and drops the ontology's version" {
    changed_package "${BATS_TEST_TMPDIR}/changed"
    grep -q 'sh:maxCount 2 ;' "${BATS_TEST_TMPDIR}/changed/shacl.ttl"
    [ "$(grep -c 'owl:versionInfo' "${BATS_TEST_TMPDIR}/changed/knowledge.ttl")" -eq 0 ]
}

@test "changed_package fails when the shapes stay unchanged" {
    sed -i '/hasE2ECartridge/,$ s/sh:maxCount 1 ;/sh:minCount 1 ;/' "${E2E_KMS}/shacl.ttl"
    run changed_package "${BATS_TEST_TMPDIR}/changed"
    [ "$status" -ne 0 ]
    [[ "$output" == *"the shapes are unchanged"* ]]
}

@test "changed_package fails when the ontology's version stays in the knowledge" {
    sed -i 's/owl:versionInfo "e2e"^^xsd:string \./owl:versionInfo "e2e" ./' "${E2E_KMS}/knowledge.ttl"
    run changed_package "${BATS_TEST_TMPDIR}/changed"
    [ "$status" -ne 0 ]
    [[ "$output" == *"owl:versionInfo is still in the knowledge"* ]]
}

@test "the check for bare negations finds one and lets the last command of a block pass" {
    cat > "${BATS_TEST_TMPDIR}/sample.bash" <<'EOF'
helper() {
    ! cmp -s a b
    echo next
}
last() {
    # a comment
    ! grep -q x y

}
explicit() {
    ! grep -q x y || return 1
    echo next
}
text() {
    cat <<'INNER'
    ! a line of a here-document
    is text
INNER
}
EOF
    run bare_negations "${BATS_TEST_TMPDIR}/sample.bash"
    [ "$status" -eq 0 ]
    [ "$output" = "${BATS_TEST_TMPDIR}/sample.bash:2: ! cmp -s a b" ]
}

@test "no bats suite or helper has a negated check that is not its block's last command" {
    mapfile -t files < <(git -C "${REPO}" ls-files '*.bats' '*.bash')
    [ "${#files[@]}" -gt 0 ]
    run bare_negations "${files[@]/#/${REPO}/}"
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}
