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
# The full K8s tests stop at once when the private runner has too little disk
# (#1610, .github/scripts/free-disk.sh).

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
CHECK="${ROOT}/.github/scripts/free-disk.sh"

setup() {
    BIN="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BIN}" "${BATS_TEST_TMPDIR}/docker" "${BATS_TEST_TMPDIR}/work"
    printf '#!/bin/sh\necho "%s"\n' "${BATS_TEST_TMPDIR}/docker" > "${BIN}/docker"
    # df answers with DOCKER_KB for Docker's directory and WORK_KB elsewhere
    cat > "${BIN}/df" <<STUB
#!/bin/sh
case "\$2" in */docker) free="\${DOCKER_KB}" ;; *) free="\${WORK_KB}" ;; esac
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/vda1 101430000 1 \${free} 1% /"
STUB
    chmod +x "${BIN}/docker" "${BIN}/df"
    export PATH="${BIN}:${PATH}" DOCKER_KB=$(( 80 * 1024 * 1024 )) WORK_KB=$(( 80 * 1024 * 1024 ))
    unset MIN_FREE_GB
    cd "${BATS_TEST_TMPDIR}/work" || return 1
}

@test "too little room where Docker keeps its data stops the run and says how much" {
    DOCKER_KB=$(( 12 * 1024 * 1024 + 5 )) run -1 bash "${CHECK}"
    [[ "${output}" == *"only 12 GB free on the runner, need 30 (${BATS_TEST_TMPDIR}/docker)"* ]]
}

@test "too little room in the workspace stops the run as well" {
    WORK_KB=$(( 3 * 1024 * 1024 )) run -1 bash "${CHECK}"
    [[ "${output}" == *"only 3 GB free on the runner, need 30 (${BATS_TEST_TMPDIR}/work)"* ]]
}

@test "the limit itself is enough, one KB less is not" {
    DOCKER_KB=$(( 30 * 1024 * 1024 )) run -0 bash "${CHECK}"
    DOCKER_KB=$(( 30 * 1024 * 1024 - 1 )) run -1 bash "${CHECK}"
    [[ "${output}" == *"only 29 GB free on the runner, need 30"* ]]
}

@test "one variable changes the limit" {
    MIN_FREE_GB=90 run -1 bash "${CHECK}"
    [[ "${output}" == *"only 80 GB free on the runner, need 90"* ]]
}

@test "an answer without a number is an error, not a pass" {
    DOCKER_KB=- run -1 bash "${CHECK}"
    [[ "${output}" == *"cannot be read"* ]]
}

@test "the K8s tests check it on the runner that builds, right after the checkout" {
    run -0 python3 - "${ROOT}/.github/workflows/k8s-tests.yaml" <<'PY'
import sys, yaml
job = yaml.safe_load(open(sys.argv[1]))['jobs']['build']
print(job['runs-on'], job['steps'][0]['uses'].split('@')[0], job['steps'][1].get('run'))
PY
    [ "${output}" = "private actions/checkout bash .github/scripts/free-disk.sh" ]
}
