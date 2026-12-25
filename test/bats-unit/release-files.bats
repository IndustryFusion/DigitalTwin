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
# The files release.yaml adds to a release (#1421), with a stand-in for gh that
# records every call.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${ROOT}/.github/scripts/release-files.sh"
IMAGES="org/kafka-bridge:v1 org/keycloak:v1"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    mkdir -p bin sboms
    export CALLS="${PWD}/calls" RELEASE=1 GITHUB_REPOSITORY=org/repo
    : > "${CALLS}"
    export ASSETS="${PWD}/assets" FAILS="${PWD}/fails" RETRY_DELAY=0
    : > "${ASSETS}"
    echo 0 > "${FAILS}"
    # Keeps the names of the uploaded files. While FAILS is above 0, an upload
    # loses its connection after the first file.
    cat > bin/gh <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "${CALLS}"
[ -n "${RELEASE}" ] || exit 1
case "$2 $*" in
    view*assets*) cat "${ASSETS}" ;;
    upload*)
        shift 5
        fails="$(cat "${FAILS}")"
        for file in "$@"; do
            echo "${file##*/}" >> "${ASSETS}"
            [ "${fails}" = 0 ] || { echo $((fails - 1)) > "${FAILS}"; exit 1; }
        done ;;
esac
STUB
    chmod +x bin/gh
    export PATH="${PWD}/bin:${PATH}"
    for name in repo kafka-bridge keycloak; do echo '{}' > "sboms/${name}.spdx.json"; done
    echo '{}' > sboms/image-sources.json
}

ALL="$(printf '%s\n' NOTICE THIRD-PARTY-LICENSES.md image-sources.json kafka-bridge.spdx.json keycloak.spdx.json repo.spdx.json)"

@test "a release gets the SBOM of the repository and of each image, the source list and the license files" {
    run -0 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [ "$(LC_ALL=C sort "${ASSETS}")" = "${ALL}" ]
}

@test "it only looks at the release and adds files, it deletes and replaces none" {
    bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [ "$(cut -d' ' -f1-2 "${CALLS}" | sort | uniq -c | tr -s ' ')" = "$(printf ' 1 release upload\n 5 release view')" ]
    run ! grep -- '--clobber' "${CALLS}"
}

@test "after a lost connection it adds the rest" {
    echo 2 > "${FAILS}"
    run -0 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [ "$(LC_ALL=C sort "${ASSETS}")" = "${ALL}" ]
}

@test "when files stay missing, the job fails and names them" {
    echo 9 > "${FAILS}"
    run -1 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [[ "${output}" == *"::error::v1.0.0 lacks"*"NOTICE"* ]]
}

@test "without a release it creates none and says what to do" {
    RELEASE='' run -1 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [[ "${output}" == *"v1.0.0 has no release yet. Create it on GitHub, then run this job again."* ]]
    [ "$(cut -d' ' -f1-2 "${CALLS}")" = "release view" ]
}

@test "an image without its SBOM: nothing is added" {
    rm sboms/keycloak.spdx.json
    run -1 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [[ "${output}" == *"keycloak.spdx.json is missing or empty"* ]]
    [ ! -s "${CALLS}" ]
}

@test "a release without its source list: nothing is added" {
    rm sboms/image-sources.json
    run -1 bash "${SCRIPT}" v1.0.0 sboms "${IMAGES}"
    [[ "${output}" == *"image-sources.json is missing or empty"* ]]
    [ ! -s "${CALLS}" ]
}

@test "no list of images is an error, not a release without SBOMs" {
    run ! bash "${SCRIPT}" v1.0.0 sboms ""
    [ ! -s "${CALLS}" ]
}

@test "release.yaml: one job may write, after the SBOMs; the sources go before the images" {
    run -0 python3 - "${ROOT}/.github/workflows/release.yaml" <<'PY'
import sys, yaml
flow = yaml.safe_load(open(sys.argv[1]))
jobs = flow['jobs']
assert flow['permissions'] == {'contents': 'read'}
assert {n: j['permissions'] for n, j in jobs.items() if 'permissions' in j} == {
    'release-files': {'contents': 'write'}, 'sbom': {'contents': 'read', 'actions': 'read'},
    'push-release-images': {'contents': 'read', 'actions': 'read'}}
assert {'sbom', 'push-release-images'} <= set(jobs['release-files']['needs'])
steps = jobs['push-release-images']['steps']
push = next(s for s in steps if s.get('id') == 'push')
assert '"${GITHUB_REF_NAME}" ${further[@]+"${further[@]}"})"' in push['run'] and 'images=' in push['run']
# built for the tag they are pushed under; git describe can name a candidate's tag on the same commit
assert next(s for s in steps if s.get('name') == 'Build Platform locally')['env'] == {'IMAGE_TAG': '${{ github.ref_name }}'}
assert not any('git describe' in s.get('run', '') for s in steps)
assert not any('publish-images.sh' in s.get('run', '') for s in steps)
# release-files reads them: sbom-<...>, the SBOMs and the list
assert {s['with']['name'] for s in steps if 'upload-artifact' in s.get('uses', '')} == {'sbom-images', 'sbom-image-sources'}
PY
}

@test "release.yaml: latest goes to a release, never to a candidate" {
    run -0 python3 - "${ROOT}/.github/workflows/release.yaml" <<'PY'
import yaml, sys
steps = yaml.safe_load(open(sys.argv[1]))['jobs']['push-release-images']['steps']
print(next(s for s in steps if s.get('id') == 'push')['run'])
PY
    script="$(sed -n '/^further=()/,/further\[@\]+/p' <<< "${output}" | sed '$d')"
    further_of() { GITHUB_REF_NAME=$1 bash -c "${script}"'; echo "${further[*]:-}"'; }
    [ "$(further_of v1.0.0)" = latest ]
    [ "$(further_of v1.2.3)" = latest ]
    [ -z "$(further_of v1.0.0-rc1)" ]
    [ -z "$(further_of v0.10-latest)" ]
}

@test "the list of images by name alone, as the release's publishing job hands it on" {
    # registry and account would make GitHub drop the job output (#1642)
    run -0 bash "${SCRIPT}" v1.0.0 sboms "kafka-bridge:v1.0.0 keycloak:v1.0.0"
    [ "$(LC_ALL=C sort "${ASSETS}")" = "${ALL}" ]
}
