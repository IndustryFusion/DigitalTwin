#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# A workflow of ours that another one calls asks for no more permissions than
# its caller grants (#1601): otherwise GitHub refuses the whole run, as it did
# with the nightly of 2026-12-21.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
CHECK="${ROOT}/.github/scripts/workflow-permissions.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    mkdir wf
}

# workflow <file> <yaml>: a workflow of the fixture directory
workflow() { printf '%s\n' "$2" > "wf/$1"; }

@test "the repository's workflows grant what the workflows they call ask for" {
    run -0 python3 "${CHECK}" "${ROOT}/.github/workflows"
    [ -z "${output}" ]
}

@test "the nightly of 2026-12-21 is refused as GitHub refused it" {
    cp "${ROOT}"/.github/workflows/*.y*ml wf/
    # call-license-scan as it was: no actions: read
    sed -i '/^  call-license-scan:/,/^  [a-z]/{/^      actions: read$/d}' wf/nightly.yaml
    run -1 python3 "${CHECK}" wf
    [ "${output}" = "nightly.yaml:call-license-scan: job sbom of license-scan.yaml asks for actions: read > none" ]
}

@test "a job of the called workflow asking for more fails, its own permissions over the workflow's" {
    workflow caller.yaml 'permissions: {contents: read}
jobs:
  call: {uses: ./.github/workflows/called.yaml}'
    workflow called.yaml 'on: {workflow_call: {}}
permissions: {contents: read}
jobs:
  fine: {runs-on: ubuntu-latest, steps: [{run: "true"}]}
  greedy: {runs-on: ubuntu-latest, permissions: {contents: read, packages: write}, steps: [{run: "true"}]}'
    run -1 python3 "${CHECK}" wf
    [ "${output}" = "caller.yaml:call: job greedy of called.yaml asks for packages: write > none" ]
}

@test "write is more than read, and the called workflow's top-level permissions count" {
    workflow caller.yaml 'permissions: {contents: read}
jobs:
  call: {uses: IndustryFusion/DigitalTwin/.github/workflows/called.yaml@main}'
    workflow called.yaml 'on: {workflow_call: {}}
permissions: {contents: write}
jobs:
  one: {runs-on: ubuntu-latest, steps: [{run: "true"}]}'
    run -1 python3 "${CHECK}" wf
    [[ "${output}" == *"called.yaml asks at its top for contents: write > read"* ]]
    [[ "${output}" == *"job one of called.yaml asks for contents: write > read"* ]]
}

@test "a nested call is checked against what the calling job passes on" {
    workflow caller.yaml 'permissions: {contents: read, actions: read}
jobs:
  call: {uses: ./.github/workflows/middle.yaml}'
    workflow middle.yaml 'on: {workflow_call: {}}
jobs:
  inner: {uses: ./.github/workflows/leaf.yaml, permissions: {contents: read}}'
    workflow leaf.yaml 'on: {workflow_call: {}}
jobs:
  reads: {runs-on: ubuntu-latest, permissions: {actions: read}, steps: [{run: "true"}]}'
    run -1 python3 "${CHECK}" wf
    # through the caller, and middle.yaml as a caller of its own
    [ "${lines[0]}" = "caller.yaml:call > middle.yaml:inner: job reads of leaf.yaml asks for actions: read > none" ]
    [ "${lines[1]}" = "middle.yaml:inner: job reads of leaf.yaml asks for actions: read > none" ]
    [ "${#lines[@]}" -eq 2 ]
}

@test "read-all and write-all are understood; a grant nobody wrote down and other repositories are not checked" {
    workflow caller.yaml 'permissions: read-all
jobs:
  call: {uses: ./.github/workflows/called.yaml}
  unwritten: {uses: ./.github/workflows/called.yaml, permissions: write-all}
  foreign: {uses: someone/else/.github/workflows/x.yaml@v1}'
    workflow called.yaml 'on: {workflow_call: {}}
jobs:
  reads: {runs-on: ubuntu-latest, permissions: {contents: read, actions: read}, steps: [{run: "true"}]}'
    workflow default.yaml 'jobs:
  call: {uses: ./.github/workflows/greedy.yaml}'
    workflow greedy.yaml 'on: {workflow_call: {}}
permissions: write-all
jobs:
  any: {runs-on: ubuntu-latest, steps: [{run: "true"}]}'
    run -0 python3 "${CHECK}" wf
    [ -z "${output}" ]
}

@test "a workflow that cannot be read is an error, not a pass" {
    workflow caller.yaml 'permissions: {contents: read}
jobs:
  call: {uses: ./.github/workflows/missing.yaml}'
    run -2 python3 "${CHECK}" wf
    [[ "${output}" == *"missing.yaml"* ]]
    workflow caller.yaml 'jobs: [unclosed'
    run -2 python3 "${CHECK}" wf
}
