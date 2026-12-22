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
# also on its schedule and by hand
assert set(clean[True]) >= {'schedule', 'workflow_dispatch', 'workflow_call'}
PY
}
