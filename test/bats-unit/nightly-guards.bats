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
# What once kept the nightly from ending or from starting its tests (#1467):
# a job without a time limit ran into GitHub's 6 hours, a timer a failed test
# left behind kept mocha alive, and a package server nothing here installs from
# answered 403 and failed every apt-get update.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
APT_UPDATE="${ROOT}/.github/scripts/apt-update.sh"

# nightly_jobs <dir>: every job nightly.yaml in <dir> runs, itself or through
# the workflows it calls, as lines "<file> <job> <timeout-minutes or none>"
nightly_jobs() {
    python3 - "$1" <<'PY'
import pathlib, sys, yaml
directory, seen, todo = pathlib.Path(sys.argv[1]), set(), ['nightly.yaml']
while todo:
    name = todo.pop()
    if name in seen:
        continue
    seen.add(name)
    for job_name, job in yaml.safe_load((directory / name).read_text())['jobs'].items():
        if 'uses' in job:       # a called workflow: its own jobs carry the limit
            todo.append(job['uses'].split('@')[0].rsplit('/', 1)[-1])
        else:
            print(name, job_name, job.get('timeout-minutes', 'none'))
PY
}

@test "every job the nightly runs has a time limit" {
    run nightly_jobs "${ROOT}/.github/workflows"
    [ "$status" -eq 0 ]
    echo "${output}"
    # it follows the calls: Build, the K8s tests and what those call
    [[ "${output}" == *"build.yaml docker-images "* ]]
    [[ "${output}" == *"k8s-tests.yaml build "* ]]
    [[ "${output}" == *"docker-clean.yaml clean-docker "* ]]
    [[ "${output}" != *" none"* ]]
}

@test "a called workflow's job without a limit is found" {
    dir="${BATS_TEST_TMPDIR}/wf"
    mkdir -p "${dir}"
    printf 'jobs:\n  call:\n    uses: o/r/.github/workflows/called.yaml@main\n' > "${dir}/nightly.yaml"
    printf 'jobs:\n  tests:\n    runs-on: x\n    steps: []\n' > "${dir}/called.yaml"
    run nightly_jobs "${dir}"
    [ "${output}" = "called.yaml tests none" ]
}

@test "the nightly can be started by hand, and never runs twice at a time" {
    run python3 -c '
import sys, yaml
nightly = yaml.safe_load(open(sys.argv[1]))
triggers = nightly[True]        # YAML 1.1 reads the key "on" as true
assert "workflow_dispatch" in triggers and "schedule" in triggers, triggers
assert nightly["concurrency"] == {"group": "nightly", "cancel-in-progress": False}
' "${ROOT}/.github/workflows/nightly.yaml"
    echo "${output}"
    [ "$status" -eq 0 ]
}

@test "every Node component's test run ends when its tests have ended" {
    # A timer or connection a failed test leaves open keeps Node alive.
    checked=0
    while read -r file; do
        while IFS=$'\t' read -r name script; do
            case "${script}" in
                *mocha*) option=--exit ;;
                *"node --test"*) option=--test-force-exit ;;
                *) continue ;;
            esac
            echo "${file} ${name}: ${script}"
            [[ " ${script} " == *" ${option} "* ]]
            checked=$((checked + 1))
        done < <(jq -r '.scripts // {} | to_entries[] | [.key, .value] | @tsv' "${ROOT}/${file}")
    done < <(git -C "${ROOT}" ls-files '*package.json')
    [ "${checked}" -ge 5 ]
}

@test "only apt-update.sh updates the package lists" {
    run grep -rnE '\bapt(-get)?\b[^#|;&]*\bupdate\b' "${ROOT}/.github" "${ROOT}"/test/*.sh \
        --include='*.sh' --include='*.yaml' --include='*.yml'
    echo "${output}"
    found=$(grep -vE '/apt-update\.sh:|:[0-9]+:[[:space:]]*#|apt-update\.sh' <<<"${output}" || true)
    [ -z "${found}" ]
}

# The sources of a GitHub runner image, and a fake apt-get that shows what it reads.
fake_apt() {
    export APT_SOURCES_DIR="${BATS_TEST_TMPDIR}/etc" PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
    mkdir -p "${APT_SOURCES_DIR}/sources.list.d" "${BATS_TEST_TMPDIR}/bin"
    echo '# see sources.list.d' > "${APT_SOURCES_DIR}/sources.list"
    printf 'deb [arch=amd64] https://packages.microsoft.com/ubuntu/24.04/prod noble main\n' \
        > "${APT_SOURCES_DIR}/sources.list.d/microsoft-prod.list"
    printf 'deb https://download.docker.com/linux/ubuntu noble stable\n' \
        > "${APT_SOURCES_DIR}/sources.list.d/docker.list"
    printf 'Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: noble\nComponents: main\n\nTypes: deb\nURIs: https://packages.microsoft.com/repos/azure-cli/\nSuites: noble\nComponents: main\n' \
        > "${APT_SOURCES_DIR}/sources.list.d/ubuntu.sources"
    cat > "${BATS_TEST_TMPDIR}/bin/apt-get" <<'SH'
#!/bin/bash
echo "ARGS $*"
for arg in "$@"; do
    case "${arg}" in
        Dir::Etc::sourcelist=*) cat "${arg#*=}" ;;
        Dir::Etc::sourceparts=*) cat "${arg#*=}"/* ;;
    esac
done
exit "${APT_RC:-0}"
SH
    printf '#!/bin/bash\nexec "$@"\n' > "${BATS_TEST_TMPDIR}/bin/sudo"
    chmod +x "${BATS_TEST_TMPDIR}/bin/apt-get" "${BATS_TEST_TMPDIR}/bin/sudo"
}

@test "apt-update.sh leaves out packages.microsoft.com, and only that" {
    fake_apt
    before=$(cat "${APT_SOURCES_DIR}"/sources.list.d/*)
    run bash "${APT_UPDATE}" -qq
    echo "${output}"
    [ "$status" -eq 0 ]
    [[ "${output}" != *microsoft* ]]
    [[ "${output}" == *"URIs: http://archive.ubuntu.com/ubuntu"* ]]
    [[ "${output}" == *"https://download.docker.com/linux/ubuntu noble stable"* ]]
    [[ "${output}" == *" -qq update"* ]]
    # the machine's own sources are untouched
    [ "$(cat "${APT_SOURCES_DIR}"/sources.list.d/*)" = "${before}" ]
}

@test "apt-update.sh still fails when a server that is needed does not answer" {
    fake_apt
    APT_RC=100 run bash "${APT_UPDATE}"
    [ "$status" -eq 100 ]
}
