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
# Build artifacts never get into the repository: running a script or a test
# writes them next to the sources, and `git add` of a directory picks them up.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

@test "no compiled Python file is tracked" {
    run -0 git -C "${ROOT}" ls-files -- '*__pycache__*' '*.pyc' '*.pyo' '*.pyd'
    [ -z "${output}" ] || { echo "tracked build artifacts:"; echo "${output}"; false; }
}

@test "git ignores compiled Python files anywhere in the repository" {
    for path in __pycache__/a.cpython-312.pyc .github/scripts/__pycache__/b.cpython-312.pyc semantic-model/x/c.pyc d.pyo; do
        git -C "${ROOT}" check-ignore -q --no-index "${path}" || { echo "not ignored: ${path}"; false; }
    done
}
