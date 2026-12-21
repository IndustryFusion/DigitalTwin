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
#
# asyncua 3 refuses node ids given as text (#1618): every install of asyncua,
# in workflows, scripts, Dockerfiles, requirements and the docs that the chain
# test runs, keeps below version 3. Not one exact version: 2.2.0 needs
# Python 3.11, and the chain test runs on 3.10 too (2.1.0). The chain test is the
# real proof.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

# installs: every line with a pip or uv command, or a requirements or project file entry, that names asyncua
installs() {
    cd "${ROOT}" || return 1
    git grep -n -iE "(pip3?|uv)[^#]*[[:space:]][\"']?asyncua\\b" -- ':!openspec/changes/archive' ':!test/bats-unit/asyncua-version.bats' || true
    git grep -n -iE "^[[:space:]\"']*asyncua\\b" -- '*requirements*.txt' '*.toml' 'setup.cfg' '*.in' || true
}

@test "every install of asyncua keeps below version 3" {
    run -0 installs
    echo "${output}"
    [ "$(wc -l <<< "${output}")" -ge 3 ]
    run ! grep -vF "'asyncua<3'" <<< "${output}"
}
