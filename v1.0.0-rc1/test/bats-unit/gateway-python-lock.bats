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
# The Python packages of the flink-sql-gateway image are locked (#1597): every
# one at its version and hash, installed only from the lock, and the build
# fails when what is installed differs from it.

# shellcheck disable=SC1003,SC2016,SC2030,SC2031  # literal text; bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
GATEWAY="${ROOT}/FlinkSqlGateway"
CHECK="${GATEWAY}/check_python_lock.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    printf 'numpy==1.24.4 \\\n    --hash=sha256:aa\n    # via pandas\nruamel-yaml==0.19.1 \\\n    --hash=sha256:bb\n' > lock.txt
}

@test "the gateway installs its Python packages only from the lock, with their hashes" {
    run -0 grep -E 'pip3? install' "${GATEWAY}/Dockerfile"
    [ "${#lines[@]}" -eq 2 ]    # the linter stage's flake8, and the image's packages
    grep -qF 'pip3 install --no-cache-dir --require-hashes -r /tmp/requirements.txt' "${GATEWAY}/Dockerfile"
    grep -qF 'python /tmp/check_python_lock.py /tmp/requirements.txt' "${GATEWAY}/Dockerfile"
    run ! grep -E 'pip3? install[^\n]*apache-flink' "${GATEWAY}/Dockerfile"
}

@test "every package of the lock has an exact version and a hash, and apache-flink is the one asked for" {
    lock="${GATEWAY}/requirements.txt"
    pinned=$(grep -cE '^[A-Za-z0-9][A-Za-z0-9._-]*==[^ ]+ \\$' "${lock}")
    [ "${pinned}" -gt 30 ]
    [ "${pinned}" -eq "$(grep -cE '^[A-Za-z0-9]' "${lock}")" ]
    # each pin is followed by at least one hash
    run -0 awk '/^[A-Za-z0-9]/ { if (name && !hashed) { print name; bad=1 } name=$1; hashed=0 }
                /--hash=sha256:[0-9a-f]{64}/ { hashed=1 }
                END { if (name && !hashed) { print name; bad=1 } exit bad }' "${lock}"
    grep -qx 'apache-flink==1.20.4 \\' "${lock}"
    grep -qx 'apache-flink==1.20.4' "${GATEWAY}/requirements.in"
}

@test "what is installed as locked passes; pip, setuptools and wheel of the interpreter don't count" {
    printf 'numpy==1.24.4\nruamel.yaml==0.19.1\npip==24.0\nsetuptools==65.5.0\n' > frozen.txt
    run -0 python3 "${CHECK}" lock.txt frozen.txt
    [ -z "${output}" ]
}

@test "a package outside the lock, a missing one and another version each fail the build" {
    printf 'numpy==2.4.0\nscipy==1.16.0\n' > frozen.txt
    run -1 python3 "${CHECK}" lock.txt frozen.txt
    [[ "${output}" == *"other version: numpy==2.4.0, locked 1.24.4"* ]]
    [[ "${output}" == *"not locked: scipy==1.16.0"* ]]
    [[ "${output}" == *"not installed: ruamel-yaml==0.19.1"* ]]
}

@test "setuptools counts when the lock pins it" {
    printf 'setuptools==81.0.0 \\\n    --hash=sha256:cc\n' >> lock.txt
    printf 'numpy==1.24.4\nruamel-yaml==0.19.1\nsetuptools==65.5.0\n' > frozen.txt
    run -1 python3 "${CHECK}" lock.txt frozen.txt
    [[ "${output}" == *"other version: setuptools==65.5.0, locked 81.0.0"* ]]
}

@test "a lock without pins is an error, not a pass" {
    printf '# nothing\n' > empty.txt
    run -2 python3 "${CHECK}" empty.txt lock.txt
    run -2 python3 "${CHECK}" missing.txt lock.txt
}
