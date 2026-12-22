#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# The pull request for THIRD-PARTY-LICENSES.md (#1421), with a stand-in for
# gh that records every call: when the script writes, what, and where never.
# And the rights of the workflows around it.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${ROOT}/.github/scripts/third-party-licenses-pr.sh"
WORKFLOWS="${ROOT}/.github/workflows"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    mkdir -p bin
    export CALLS="${PWD}/calls" OPEN='' BRANCH_EXISTS='' TOUCHED=THIRD-PARTY-LICENSES.md PROPOSED="${PWD}/proposed.md"
    : > "${CALLS}"
    cat > bin/gh <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "${CALLS}"
case "$*" in
    *"/pulls?"*) echo "${OPEN}" ;;
    # gh rewrites escape sequences in a file it prints, not in base64
    *"/contents/"*"raw+json"*) sed 's/\\u001b/^[/g' "${PROPOSED}" ;;
    *"/contents/"*) echo proposed1 ;;
    *"/git/blobs/proposed1"*) base64 "${PROPOSED}" ;;
    *"/git/ref/heads/automation/"*) [ -n "${BRANCH_EXISTS}" ] ;;
    *"/git/ref/heads/"*) echo parent1 ;;
    *"/git/blobs"*) echo blob1 ;;
    *"/git/trees"*) echo tree1 ;;
    *"/git/commits"*) echo commit1 ;;
    *"/commits/commit1"*) echo "${TOUCHED}" ;;
    *"/pulls"*) echo "opened pull request #7" ;;
esac
STUB
    chmod +x bin/gh
    export PATH="${PWD}/bin:${PATH}" GITHUB_REPOSITORY=org/repo GITHUB_REF_NAME=main
    printf 'Generated from the FOSSA report of 2026-12-17, revision 1.\ntext \\u001b[\n' > new.md
    echo '- pkg-c (3.0): MIT' > changes.md
}

writes() { grep -E -- '-X |/git/refs |/git/refs$|/pulls -f|-X PATCH' "${CALLS}" || true; }

@test "a change opens a pull request from the fixed branch" {
    run -0 bash "${SCRIPT}" new.md changes.md
    [[ "${output}" == *"opened pull request #7"* ]]
    grep -qF 'ref=refs/heads/automation/third-party-licenses -f sha=commit1' "${CALLS}"
    grep -qF 'head=automation/third-party-licenses -f base=main' "${CALLS}"
}

@test "an open pull request with another content is updated" {
    export OPEN=5 BRANCH_EXISTS=1
    echo 'other text' > proposed.md
    run -0 bash "${SCRIPT}" new.md changes.md
    [[ "${output}" == *"updated pull request #5"* ]]
    grep -qF -- '-X PATCH repos/org/repo/git/refs/heads/automation/third-party-licenses' "${CALLS}"
    grep -qF -- '-X PATCH repos/org/repo/pulls/5' "${CALLS}"
}

@test "an open pull request that proposes the same is left alone" {
    export OPEN=5 BRANCH_EXISTS=1
    sed 's/2026-12-17, revision 1/2026-12-16, revision 0/' new.md > proposed.md
    run -0 bash "${SCRIPT}" new.md changes.md
    [[ "${output}" == *"already proposes this"* ]]
    [ -z "$(writes)" ]
}

@test "a commit that changes another file is not pushed" {
    export TOUCHED=$'THIRD-PARTY-LICENSES.md\nREADME.md'
    run -1 bash "${SCRIPT}" new.md changes.md
    [[ "${output}" == *"nothing pushed"* ]]
    [ -z "$(writes)" ]
}

@test "it writes the base branch in no case, and never merges" {
    for OPEN in '' 5; do
        for BRANCH_EXISTS in '' 1; do
            export OPEN BRANCH_EXISTS
            echo 'other text' > proposed.md
            bash "${SCRIPT}" new.md changes.md
        done
    done
    [ -n "$(writes)" ]
    run ! grep -E 'refs/heads/main|/merge' "${CALLS}"
    GITHUB_REF_NAME=automation/third-party-licenses run -1 bash "${SCRIPT}" new.md changes.md
}

# rights <workflow>: "<job> <its write permissions> <key|-> " per job
rights() {
    python3 - "$1" <<'PY'
import sys, yaml
flow = yaml.safe_load(open(sys.argv[1]))
assert flow['permissions'] == {'contents': 'read'}, flow['permissions']
for name, job in flow['jobs'].items():
    write = [k for k, v in (job.get('permissions') or {}).items() if v == 'write']
    key = 'key' if 'FOSSA_API_KEY' in str(job) else '-'
    print(name, ','.join(sorted(write)) or 'reads', key)
PY
}

@test "one job may write, and it does not get FOSSA's key" {
    run -0 rights "${WORKFLOWS}/license-scan.yaml"
    [ "${output}" = "$(printf 'fossa reads key\nthird-party-file reads -\npropose contents,pull-requests -\nsbom reads -')" ]
    run -0 rights "${WORKFLOWS}/sbom.yaml"
    [ "${output}" = "$(printf 'repository reads -\nimage reads -\nsources reads -')" ]
    run -0 rights "${WORKFLOWS}/nightly.yaml"
    [ "$(grep -v ' reads -$' <<< "${output}")" = "call-license-scan contents,pull-requests key" ]
}

@test "the nightly asks for the file and the SBOMs, and has one tag for its images and their sources" {
    run -0 python3 - "${WORKFLOWS}/nightly.yaml" <<'PY'
import sys, yaml
jobs = yaml.safe_load(open(sys.argv[1]))['jobs']
assert jobs['call-license-scan']['with'] == {'update': True}
assert 'with' not in jobs['call-sbom']
steps = jobs['push-images']['steps']
push = next(s for s in steps if s.get('id') == 'push')
# latest is the newest release; a nightly moves nightly
assert 'publish-with-sources.sh "$RUNNER_TEMP/publish" "${TAG}" nightly)' in push['run'] and 'latest' not in push['run']
assert not any('publish-images.sh' in s.get('run', '') for s in steps)
assert {s['with']['name'] for s in steps if 'upload-artifact' in s.get('uses', '')} == {'sbom-images', 'sbom-image-sources'}
# the tag the images are built for is the tag they are pushed under, and no other step reads the clock
tag = '${{ needs.tag.outputs.tag }}'
assert push['env']['TAG'] == tag and jobs['call-test']['with'] == {'image-tag': tag}
assert {'tag', 'call-test'} <= set(jobs['push-images']['needs'])
assert [n for n, j in jobs.items() if any('date' in s.get('run', '') for s in j.get('steps', []))] == ['tag']
build = yaml.safe_load(open(sys.argv[1].replace('nightly', 'k8s-tests')))['jobs']['build']['steps']
assert next(s for s in build if s.get('name') == 'Build Platform locally')['env'] == {'IMAGE_TAG': '${{ inputs.image-tag }}'}
# nothing waits for the licenses: they can't keep the tests or the images back
for name, job in jobs.items():
    needs = job.get('needs', [])
    assert 'call-license-scan' not in needs and 'call-sbom' not in needs, name
PY
}
