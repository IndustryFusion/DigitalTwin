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
# The version of the platform is the same everywhere, and a release tag names it
# before anything is built (#1438, .github/scripts/release_version.py). The
# steps of the release are rehearsed on a copy of the files; no tag is needed.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

setup() {
    TREE="${BATS_TEST_TMPDIR}/tree"
    mkdir -p "${TREE}/.github/scripts" "${TREE}/helm/charts"
    cp "${ROOT}/.github/scripts/release_version.py" "${TREE}/.github/scripts/"
    cp "${ROOT}/.env" "${TREE}/"
    cp "${ROOT}/helm/common.yaml" "${TREE}/helm/"
    cp -r "${ROOT}/helm/charts/." "${TREE}/helm/charts/"
    printf '# Release Notes\n\n## v1.0.0\n\nText.\n' > "${TREE}/RELEASE-NOTES.md"
    VERSION="${TREE}/.github/scripts/release_version.py"
}

@test "rehearsal: the candidate, then the release, each a commit of its own that only its own tag fits" {
    python3 "${VERSION}" set v1.0.0-rc1
    run -0 python3 "${VERSION}" check v1.0.0-rc1
    run -1 python3 "${VERSION}" check v1.0.0
    [[ "${output}" == *"::error::.env has v1.0.0-rc1, not v1.0.0"* ]]
    python3 "${VERSION}" set v1.0.0
    run -0 python3 "${VERSION}" check v1.0.0
    run -1 python3 "${VERSION}" check v1.0.0-rc1
    run -1 python3 "${VERSION}" check v1.0.1
    # what an installation reads
    [ "$(cat "${TREE}/.env")" = DOCKER_TAG=v1.0.0 ]
    [ "$(yq .mainVersion - < "${TREE}/helm/common.yaml")" = v1.0.0 ]
    [ "$(yq .version - < "${TREE}/helm/charts/flink/Chart.yaml")" = 1.0.0 ]
}

@test "set changes the version lines and nothing else" {
    cp -r "${TREE}" "${BATS_TEST_TMPDIR}/before"
    python3 "${VERSION}" set v9.8.7
    run diff -r "${BATS_TEST_TMPDIR}/before" "${TREE}"
    run ! grep -E '^[<>]' <<<"$(grep -vE '^[<>] (DOCKER_TAG=|mainVersion: |version: )' <<<"${output}")"
    # the versions of what the charts install stay
    [ "$(yq .appVersion - < "${TREE}/helm/charts/flink/Chart.yaml")" = "$(yq .appVersion - < "${ROOT}/helm/charts/flink/Chart.yaml")" ]
    [ "$(yq '.dependencies[0].version' - < "${TREE}/helm/charts/velero/Chart.yaml")" = "$(yq '.dependencies[0].version' - < "${ROOT}/helm/charts/velero/Chart.yaml")" ]
}

@test "one place that was forgotten stops the release and is named" {
    python3 "${VERSION}" set v1.0.0
    sed -i 's/^mainVersion: .*/mainVersion: v0.10/' "${TREE}/helm/charts/fuseki/values.yaml"
    run -1 python3 "${VERSION}" check v1.0.0
    [ "${output}" = "::error::helm/charts/fuseki/values.yaml has v0.10, not v1.0.0" ]
}

@test "a release without its section in the release notes stops" {
    python3 "${VERSION}" set v1.0.0
    printf '# Release Notes\n\n## v0.9.0\n' > "${TREE}/RELEASE-NOTES.md"
    run -1 python3 "${VERSION}" check v1.0.0
    [[ "${output}" == *'RELEASE-NOTES.md has no section "## v1.0.0"'* ]]
    rm "${TREE}/RELEASE-NOTES.md"
    run -1 python3 "${VERSION}" check v1.0.0
}

@test "what is no version is refused, and nothing is written" {
    before=$(cat "${TREE}/.env")
    for tag in 1.0.0 v1.0 v1.0.0-RC1 v1.0.0-rc vtest 'v1.0.0 x' ''; do
        run -2 python3 "${VERSION}" set "${tag}"
        run -2 python3 "${VERSION}" check "${tag}"
    done
    [ "$(cat "${TREE}/.env")" = "${before}" ]
}

@test "release.yaml checks the tag first, and every other job waits for it" {
    run -0 python3 - "${ROOT}/.github/workflows/release.yaml" <<'PY'
import sys
import yaml
jobs = yaml.safe_load(open(sys.argv[1]))['jobs']
steps = jobs['version']['steps']
assert steps[-1]['run'] == 'python3 .github/scripts/release_version.py check "$TAG"', steps[-1]
assert steps[-1]['env']['TAG'] == '${{ github.ref_name }}'
assert 'needs' not in jobs['version'] and 'if' not in jobs['version']


def before(name):
    needs = jobs[name].get('needs') or []
    needs = [needs] if isinstance(needs, str) else needs
    return set(needs).union(*(before(n) for n in needs))


for name in jobs:
    assert name == 'version' or 'version' in before(name), name
PY
}

@test "every place that carries the version has the same one" {
    run -0 python3 "${ROOT}/.github/scripts/release_version.py" check
}
