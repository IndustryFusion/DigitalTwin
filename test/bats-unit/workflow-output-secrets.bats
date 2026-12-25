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
# GitHub Actions drops a job output that holds a secret's value ("Skip output
# ... since it may contain secret"). In the release of v1.0.0-rc1 the image
# list of push-release-images was dropped that way, because the job read the
# namespace from a secret (#1642). So a job whose outputs another job reads
# gets no secret but the Docker Hub login, whose values are in no output.

# shellcheck disable=SC2016  # literal text
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

check() {  # check <directory of workflows>
    python3 - "$1" <<'PY'
import pathlib
import re
import sys
import yaml

ALLOWED = {'DOCKER_USERNAME', 'DOCKER_PASSWORD', 'GITHUB_TOKEN'}
bad = []
for path in sorted(pathlib.Path(sys.argv[1]).glob('*.y*ml')):
    jobs = (yaml.safe_load(path.read_text()) or {}).get('jobs') or {}
    text = path.read_text()
    for name, job in jobs.items():
        if not isinstance(job, dict) or not job.get('outputs'):
            continue
        if f'needs.{name}.outputs.' not in text and 'workflow_call' not in text:
            continue
        envs = [job.get('env') or {}] + [s.get('env') or {} for s in job.get('steps') or []]
        for env in envs:
            for value in env.values():
                for secret in re.findall(r'secrets\.([A-Za-z_][A-Za-z0-9_]*)', str(value)):
                    if secret not in ALLOWED:
                        bad.append(f'{path.name} {name}: secrets.{secret}')
print('\n'.join(bad))
sys.exit(1 if bad else 0)
PY
}

@test "no job whose outputs are read gets a secret but the Docker Hub login" {
    run -0 check "${ROOT}/.github/workflows"
}

@test "the check finds a job that reads a secret into its env while another job reads its outputs" {
    mkdir -p "${BATS_TEST_TMPDIR}/wf"
    cat > "${BATS_TEST_TMPDIR}/wf/release.yaml" <<'YAML'
jobs:
  push:
    outputs:
      images: ${{ steps.push.outputs.images }}
    env:
      DOCKER_PASSWORD: ${{ secrets.DOCKER_PASSWORD }}
      DOCKER_PREFIX: ${{ secrets.DOCKER_PREFIX }}
    steps:
      - id: push
        run: echo
  files:
    needs: push
    steps:
      - env:
          IMAGES: ${{ needs.push.outputs.images }}
        run: echo
YAML
    run -1 check "${BATS_TEST_TMPDIR}/wf"
    [ "${output}" = "release.yaml push: secrets.DOCKER_PREFIX" ]
}

@test "release.yaml's push-release-images publishes under the scripts' default namespace" {
    run ! grep -n 'DOCKER_PREFIX' "${ROOT}/.github/workflows/release.yaml"
    grep -q 'prefix="${target}/${DOCKER_PREFIX:-ibn40}"' "${ROOT}/.github/scripts/publish-images.sh"
}
