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
# The judgement of the suites about verdicts that are withdrawn and set again
# (test/bats/lib/verdicts.bash, openspec shacl2flink/validation-state, "The last
# record of a verdict counts"): the pair is accepted, every lasting change fails.

setup() {
    # shellcheck source=/dev/null  # checked on its own
    . "${BATS_TEST_DIRNAME}/../bats/lib/verdicts.bash"
    COUNT='{"resource":"urn:m:1","constraint_id":43,"event":"CountConstraintComponent(p)","instance":""}'
    XONE='{"resource":"urn:m:1","constraint_id":47,"event":"XoneConstraintComponent(p)","instance":"[0]"}'
    RAISED='{"triggered":true,"severity":"warning","text":"50 is not <= 10. AND 50 is not >= 100."}'
    MISSING='{"triggered":true,"severity":"warning","text":"Found 0 properties instead of [1, 1]!"}'
    {
        printf '%s\t%s\n' "${COUNT}" "${MISSING}"
        printf '%s\tnull\n' "${COUNT}"
        printf '%s\t%s\n' "${XONE}" "${RAISED}"
    } > "${BATS_TEST_TMPDIR}/records"
    last_verdicts < "${BATS_TEST_TMPDIR}/records" > "${BATS_TEST_TMPDIR}/before"
}

# after <record>...: the verdicts once these records have followed
after() {
    { cat "${BATS_TEST_TMPDIR}/records"; printf '%s\n' "$@"; } | last_verdicts > "${BATS_TEST_TMPDIR}/after"
}

@test "the last record of each verdict, a withdrawn one holds no more" {
    [ "$(cat "${BATS_TEST_TMPDIR}/before")" = "${XONE}"$'\t'"${RAISED}" ]
}

@test "pairs that end where they began are no change" {
    # as recorded: a false raise of the count, a false clear of the xone
    after "${COUNT}"$'\t'"${MISSING}" "${XONE}"$'\tnull' "${COUNT}"$'\tnull' "${XONE}"$'\t'"${RAISED}"
    same_verdicts "${BATS_TEST_TMPDIR}/before" "${BATS_TEST_TMPDIR}/after"
}

@test "a verdict that stays withdrawn, stays raised or has another text is a change" {
    after "${XONE}"$'\tnull'
    run same_verdicts "${BATS_TEST_TMPDIR}/before" "${BATS_TEST_TMPDIR}/after"
    [ "$status" -eq 1 ]
    [[ "${output}" == "lasting change, before: "*XoneConstraintComponent* ]]
    after "${COUNT}"$'\t'"${MISSING}"
    run same_verdicts "${BATS_TEST_TMPDIR}/before" "${BATS_TEST_TMPDIR}/after"
    [ "$status" -eq 1 ]
    [[ "${output}" == "lasting change, after:  "*CountConstraintComponent* ]]
    after "${XONE}"$'\tnull' "${XONE}"$'\t'"${RAISED/50 is not <= 10. AND 50 is not >= 100./50 is not <= 10.}"
    run same_verdicts "${BATS_TEST_TMPDIR}/before" "${BATS_TEST_TMPDIR}/after"
    [ "$status" -eq 1 ]
    [ "${#lines[@]}" -eq 2 ]
}

@test "an alert keeps its text: no record, the same raise, a clear followed by it" {
    alert_keeps_text "a; b" < /dev/null
    printf 'ALERT a; b\n' | alert_keeps_text "a; b"
    printf 'CLEAR\nALERT a; b\n' | alert_keeps_text "a; b"
    printf 'CLEAR\nALERT a; b\nCLEAR\nALERT a; b\n' | alert_keeps_text "a; b"
}

@test "an alert that stays cleared, has another text or misses a solution is refused" {
    run alert_keeps_text "a; b" <<< $'CLEAR'
    [ "$status" -eq 1 ]
    [ "${output}" = "the alert stays cleared" ]
    run alert_keeps_text "a; b" <<< $'CLEAR\nALERT a; b\nCLEAR'
    [ "$status" -eq 1 ]
    for text in "a" "b; a" "a; b; c" ""; do
        run alert_keeps_text "a; b" <<< $'CLEAR\nALERT '"${text}"$'\nALERT a; b'
        [ "$status" -eq 1 ]
        [[ "${output}" == "another record than the raise with the same text: ALERT ${text}" ]]
    done
}

# bats resolves a load only when the suite runs on the cluster. ../lib is a
# link that some targets of shacl2flink's Makefile make before their suites.
@test "every library a shacl2flink suite loads is there when its target runs it" {
    local root="${BATS_TEST_DIRNAME}/../.." dir file library suite recipe seen=0
    dir="${root}/semantic-model/shacl2flink"
    while IFS=: read -r file library; do
        suite=$(basename "$(dirname "${file}")")
        seen=$((seen + 1))
        if [[ "${library}" == ../lib/* ]]; then
            [ -f "${root}/test/bats/lib/${library#../lib/}.bash" ] || [[ "${library}" == ../lib/@(utils|detik) ]]
            while read -r recipe; do
                grep -q 'ln -fs ../../../../test/bats/lib tests/bats/lib' <<<"${recipe//$'\x1f'/$'\n'}" || {
                    echo "${suite} loads ${library}, and a target runs it without the link: ${recipe%%:*}"; false; }
            done < <(awk -v suite="${suite}" '/^#/ { next } /^[^\t#][^=]*:/ { if (r ~ suite "([^a-z-]|$)") print r; r = "" }
                { r = r $0 "\x1f" } END { if (r ~ suite "([^a-z-]|$)") print r }' "${dir}/Makefile" | grep 'bats ')
        else
            [ -f "$(dirname "${file}")/${library}.bash" ] || { echo "${file}: no ${library}.bash"; false; }
        fi
    done < <(grep -rhoH '^load "[^"]*"' --include='*.bats' "${dir}/tests/bats" | sed 's/:load "/:/; s/"$//')
    [ "${seen}" -ge 5 ]
}
