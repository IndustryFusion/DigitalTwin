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
# An interactive debug shell in a CI job (tmate, upterm) reaches everything the
# job holds: its checkout, its tokens and the secrets of its steps (#1412). A
# workflow may open one only when somebody asked for it (the label ci-debug on
# the pull request, or the input debug of a manual run), after a failure, and
# only for the actor who started the run.

bats_require_minimum_version 1.5.0

WORKFLOWS="${BATS_TEST_DIRNAME}/../../.github/workflows"

# debug_steps <dir>: every step of every workflow in <dir> whose action opens a
# remote shell, as JSON lines {file, job, name, uses, if, with}
debug_steps() {
    python3 - "$1" <<'PY'
import json, pathlib, re, sys, yaml
for path in sorted(pathlib.Path(sys.argv[1]).glob('*.y*ml')):
    jobs = (yaml.safe_load(path.read_text()) or {}).get('jobs') or {}
    for job_name, job in jobs.items():
        for step in (job or {}).get('steps') or []:
            uses = str(step.get('uses', ''))
            if re.search(r'tmate|upterm', uses, re.I):
                print(json.dumps({'file': path.name, 'job': job_name, 'name': step.get('name', ''), 'uses': uses,
                                  'if': str(step.get('if', '')), 'with': step.get('with') or {}}))
PY
}

# unrestricted <dir>: the debug steps that are not opt-in, not after a failure,
# or not limited to the actor, one line each
unrestricted() {
    debug_steps "$1" | python3 -c '
import json, sys
for line in sys.stdin:
    step = json.loads(line)
    cond, limit = step["if"], step["with"].get("limit-access-to-actor")
    missing = [what for what, ok in (
        ("after a failure", "failure()" in cond),
        ("opt-in (ci-debug label or input debug)", "ci-debug" in cond and "inputs.debug" in cond),
        ("limit-access-to-actor: true", limit is True or str(limit).lower() == "true")) if not ok]
    if missing:
        print("%s %s \"%s\" (%s): missing %s" % (step["file"], step["job"], step["name"], step["uses"], ", ".join(missing)))
'
}

@test "no workflow opens a debug shell that is not opt-in, after a failure and limited to the actor" {
    run unrestricted "${WORKFLOWS}"
    [ "$status" -eq 0 ]
    echo "${output}"
    [ -z "${output}" ]
}

@test "the check finds the debug shells of Build, so it reads the workflows at all" {
    run debug_steps "${WORKFLOWS}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *'"file": "build.yaml"'* ]]
}

@test "an upterm step on failure, without opt-in or limit, is refused by name" {
    dir="${BATS_TEST_TMPDIR}/wf"
    mkdir -p "${dir}"
    cat > "${dir}/release.yaml" <<'YAML'
on: push
jobs:
  push:
    runs-on: ubuntu-latest
    steps:
      - name: Setup upterm session
        if: failure()
        uses: lhotari/action-upterm@v1
YAML
    run unrestricted "${dir}"
    [ "$status" -eq 0 ]
    [[ "${output}" == *'release.yaml push "Setup upterm session"'* ]]
    [[ "${output}" == *'opt-in'* ]]
    [[ "${output}" == *'limit-access-to-actor'* ]]
}

@test "a tmate step that is opt-in, after a failure and limited to the actor passes" {
    dir="${BATS_TEST_TMPDIR}/ok"
    mkdir -p "${dir}"
    cat > "${dir}/build.yaml" <<'YAML'
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - name: Setup tmate session
        if: ${{ failure() && (contains(github.event.pull_request.labels.*.name, 'ci-debug') || inputs.debug) }}
        uses: mxschmitt/action-tmate@v3
        with:
          limit-access-to-actor: true
YAML
    run unrestricted "${dir}"
    [ "$status" -eq 0 ]
    [ -z "${output}" ]
}
