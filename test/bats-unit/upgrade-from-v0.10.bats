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
# The upgrade test from v0.10 (#1438) runs the install scripts of v0.10, which
# change the machine they run on: it refuses anything but a GitHub-hosted
# runner before it does anything, and its workflow never uses a self-hosted one.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${ROOT}/test/upgrade-from-v0.10/test.sh"
WORKFLOW="${ROOT}/.github/workflows/upgrade-from-v0.10.yaml"

# guarded <env...>: runs test.sh with a git that records whether it was called
guarded() {
    mkdir -p "${BATS_TEST_TMPDIR}/bin"
    printf '#!/bin/sh\necho called >> "%s/git-called"\n' "${BATS_TEST_TMPDIR}" > "${BATS_TEST_TMPDIR}/bin/git"
    chmod +x "${BATS_TEST_TMPDIR}/bin/git"
    run env -i PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" HOME="${HOME}" "$@" bash "${SCRIPT}" images.tar.zst
}

@test "on the self-hosted runner the upgrade test stops before it does anything" {
    guarded SELF_HOSTED_RUNNER=true GITHUB_ACTIONS=true RUNNER_ENVIRONMENT=github-hosted
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"SELF_HOSTED_RUNNER is set"* ]]
    [ ! -e "${BATS_TEST_TMPDIR}/git-called" ]
}

@test "outside GitHub Actions, and on a self-hosted runner that doesn't say so, it stops too" {
    guarded
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"not a GitHub-hosted runner"* ]]
    guarded GITHUB_ACTIONS=true RUNNER_ENVIRONMENT=self-hosted
    [ "${status}" -ne 0 ]
    [[ "${output}" == *"not a GitHub-hosted runner"* ]]
    [ ! -e "${BATS_TEST_TMPDIR}/git-called" ]
}

@test "the workflow runs on GitHub-hosted runners only, checks it first, and the nightly calls it without waiting on it" {
    run python3 - "${WORKFLOW}" "${ROOT}/.github/workflows/nightly.yaml" <<'PY'
import sys, yaml
jobs = yaml.safe_load(open(sys.argv[1]))['jobs']
for name, job in jobs.items():
    assert job['runs-on'].startswith('ubuntu-'), (name, job['runs-on'])
    assert job['timeout-minutes'], name
first = jobs['upgrade']['steps'][0]
assert first['name'] == 'Never on a self-hosted runner' and 'SELF_HOSTED_RUNNER' in first['run'] and 'exit 1' in first['run'], first
nightly = yaml.safe_load(open(sys.argv[2]))['jobs']
assert any(j.get('uses', '').endswith('/upgrade-from-v0.10.yaml@main') for j in nightly.values())
# a quirk of v0.10 shows red in the nightly but never stops its images
caller = [n for n, j in nightly.items() if j.get('uses', '').endswith('/upgrade-from-v0.10.yaml@main')][0]
for name, job in nightly.items():
    needs = job.get('needs', [])
    assert caller not in ([needs] if isinstance(needs, str) else needs), (name, needs)
PY
    echo "${output}"
    [ "${status}" -eq 0 ]
}
