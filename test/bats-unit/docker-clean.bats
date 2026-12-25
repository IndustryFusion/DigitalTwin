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
# The Docker cleanup runs on the runner that builds the nightly and runs the
# K8s tests (#1626), and that build waits for it.

# shellcheck disable=SC2016  # literal stub text
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

@test "the cleanup runs on the K8s tests' runner, and their build waits for it" {
    run -0 python3 - "${ROOT}/.github/workflows" <<'PY'
import pathlib
import sys
import yaml

wf = pathlib.Path(sys.argv[1])
clean = yaml.safe_load((wf / 'docker-clean.yaml').read_text())
k8s = yaml.safe_load((wf / 'k8s-tests.yaml').read_text())['jobs']
nightly = yaml.safe_load((wf / 'nightly.yaml').read_text())['jobs']

[job] = clean['jobs'].values()
assert job['runs-on'] == 'private', job['runs-on']
assert k8s['clean-docker']['uses'] == './.github/workflows/docker-clean.yaml'
assert k8s['build']['needs'] == 'clean-docker', k8s['build'].get('needs')
assert k8s['build']['runs-on'] == job['runs-on'], k8s['build']['runs-on']
# the nightly builds and pushes on the same runner
assert {j['runs-on'] for j in nightly.values() if 'runs-on' in j and 'push' in str(j.get('steps', ''))} <= {'private'}
# by hand too, and never on a schedule (#1641)
assert set(clean[True]) == {'workflow_dispatch', 'workflow_call'}
PY
}

# The cleanup has no schedule, and started by hand it first checks that no run
# of the K8s tests or of the nightly is in progress (#1641).

@test "the cleanup has no schedule, and its check runs only when started by hand" {
    run -0 python3 - "${ROOT}/.github/workflows/docker-clean.yaml" <<'PY'
import sys
import yaml

wf = yaml.safe_load(open(sys.argv[1]))
assert set(wf[True]) == {'workflow_dispatch', 'workflow_call'}, wf[True]
[job] = wf['jobs'].values()
check = [s for s in job['steps'] if s.get('run') == 'bash .github/scripts/no-k8s-tests-running.sh']
assert check and check[0]['if'] == "github.workflow == 'Docker cache cleanup'", check
assert wf['name'] == 'Docker cache cleanup'
# the check comes before anything is deleted
names = [s.get('name', '') for s in job['steps']]
assert names.index(check[0]['name']) < names.index('Hard prune docker')
PY
}

guard() {  # guard <runs JSON>: the check against a curl stub answering with it
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '%s' "$1" > "${BATS_TEST_TMPDIR}/runs.json"
    printf '#!/bin/sh\necho "$*" > "%s/curl-args"\n[ -n "${CURL_FAILS}" ] && exit 22\ncat "%s/runs.json"\n' \
        "${BATS_TEST_TMPDIR}" "${BATS_TEST_TMPDIR}" > "${BATS_TEST_TMPDIR}/bin/curl"
    chmod +x "${BATS_TEST_TMPDIR}/bin/curl"
    PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" GITHUB_REPOSITORY=IndustryFusion/DigitalTwin \
        bash "${ROOT}/.github/scripts/no-k8s-tests-running.sh"
}

@test "a running nightly or K8s-tests run, also of a pull request, stops the cleanup" {
    run -1 guard '{"workflow_runs":[{"name":"Nigthly","id":51584560057,"path":".github/workflows/nightly.yaml","event":"workflow_dispatch","head_branch":"main"}]}'
    [[ "${output}" == *"the K8s tests use the cluster now"* ]]
    [[ "${output}" == *"Nigthly 51584560057 (workflow_dispatch, main)"* ]]
    run -1 guard '{"workflow_runs":[{"name":"K8s tests","id":7,"path":".github/workflows/k8s-tests.yaml","event":"pull_request","head_branch":"gh-1-x"}]}'
    [[ "${output}" == *"K8s tests 7 (pull_request, gh-1-x)"* ]]
    # it asks only for runs in progress, of this repository
    grep -q 'repos/IndustryFusion/DigitalTwin/actions/runs?status=in_progress' "${BATS_TEST_TMPDIR}/curl-args"
}

@test "other running workflows don't stop it, and none at all doesn't either" {
    run -0 guard '{"workflow_runs":[{"name":"Build","id":1,"path":".github/workflows/build.yaml","event":"push","head_branch":"main"}]}'
    [[ "${output}" == *"no run of the K8s tests or of the nightly is in progress"* ]]
    run -0 guard '{"workflow_runs":[]}'
}

@test "when the list of runs can't be read, nothing is cleaned up" {
    CURL_FAILS=1 run -1 guard '{}'
    [[ "${output}" == *"can't be read; nothing is cleaned up"* ]]
}
