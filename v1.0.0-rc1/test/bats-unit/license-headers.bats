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
# The license header check (#1421). Its last test is the check itself: a new
# source file without a header fails Build here.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
CHECK="${ROOT}/.github/scripts/license-headers.sh"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    git init -q .
    printf '#!/bin/bash\n# Licensed under the Apache License, Version 2.0 (the "License");\n' > good.sh
    git add good.sh
}

@test "a file with the header passes" {
    run -0 bash "${CHECK}" "${PWD}"
    [ "${output}" = "every source file has a license header" ]
}

@test "a source file without it fails and is named, whatever its language and folder" {
    mkdir -p 'some folder'
    for file in a.py b.js c.mjs d.java e.sh f.bash 'some folder/g.bats'; do
        echo 'code' > "${file}"
        git add "${file}"
        run -1 bash "${CHECK}" "${PWD}"
        [[ "${output}" == *"no license header: ${file}"* ]]
        git rm -q --cached "${file}"
    done
}

@test "the BSD header of the files taken over from Intel passes" {
    printf '/*\nRedistribution and use in source and binary forms, with or without\n*/\n' > old.js
    git add old.js
    run -0 bash "${CHECK}" "${PWD}"
}

@test "empty files, other files and files git does not track are not asked" {
    : > __init__.py
    echo text > notes.md
    git add __init__.py notes.md
    echo code > untracked.py
    run -0 bash "${CHECK}" "${PWD}"
}

@test "every source file of this repository has a license header" {
    run -0 bash "${CHECK}" "${ROOT}"
}
