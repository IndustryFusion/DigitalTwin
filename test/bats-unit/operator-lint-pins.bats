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
# The FlinkSqlServicesOperator image fails to build unless pylint rates the
# operator 10/10, so its lint tools are installed at fixed versions: a new
# pylint or astroid release must arrive as one deliberate change, not as a red
# image build on every pull request (gh-1338). astroid is pinned on its own --
# a pylint pin alone lets it move within pylint's range.

bats_require_minimum_version 1.5.0

DOCKERFILE="${BATS_TEST_DIRNAME}/../../FlinkSqlServicesOperator/Dockerfile"

# The packages the precheck stage installs with pip, one per line.
precheck_packages() {
    awk '/^FROM / { stage = ($0 ~ /as precheck/) } stage && /pip3? install/' "${DOCKERFILE}" \
        | grep -v -- '-r ' | sed 's/.*pip3\{0,1\} install//' | tr ' ' '\n' | grep -v '^$'
}

@test "the precheck stage installs pylint, astroid and pycodestyle" {
    run precheck_packages
    [ "$status" -eq 0 ]
    for tool in pylint astroid pycodestyle; do
        echo "$output" | grep -q "^${tool}==" || { echo "${tool} is not installed with a version"; false; }
    done
}

@test "every lint tool of the precheck stage has an exact version" {
    run precheck_packages
    [ "$status" -eq 0 ]
    for tool in pylint astroid pycodestyle; do
        line=$(echo "$output" | grep -E "^${tool}([=<>~!]|$)")
        echo "${tool}: ${line}"
        [[ "${line}" =~ ^${tool}==[0-9]+(\.[0-9]+)*$ ]]
    done
}

@test "the 10/10 pylint gate is still there" {
    grep -q 'python3 -m pylint --disable=fixme,R0917,C0103 /opt/\*.py' "${DOCKERFILE}"
}
