#!/usr/bin/env bash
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
# Runs a script of the charts for a test: on this machine, or, with
# SCRIPTS_IN_IMAGE=true, in the image its CronJob uses. The tools there are
# older: jq 1.6 took the watchdog's program for a syntax error and an empty
# input for a success, while every test passed with the jq of the runner.

# image_of <chart template>: the image that runs its script
image_of() {
    grep -oE 'bitnamilegacy/kubectl:[^ "]+' "$1" | head -1
}

# One container for all tests of a file. They keep their files below TMPDIR.
setup_file() {
    [ "${SCRIPTS_IN_IMAGE:-false}" = true ] || return 0
    local tmp=${TMPDIR:-/tmp}
    SCRIPT_CONTAINER=$(docker run -d --rm --network host --user "$(id -u):$(id -g)" -v "${tmp}:${tmp}" --entrypoint sleep \
        "docker.io/$(image_of "${TEMPLATE}")" 3600)
    export SCRIPT_CONTAINER
}

teardown_file() {
    [ -z "${SCRIPT_CONTAINER:-}" ] || docker stop -t 0 "${SCRIPT_CONTAINER}" >/dev/null
}

# run_script <script in WORK>: with the environment the test has set
run_script() {
    if [ -z "${SCRIPT_CONTAINER:-}" ]; then
        bash "${WORK}/$1"
        return
    fi
    # what the test exported, without what belongs to this machine
    export -p | grep -E '^declare -x [A-Za-z_0-9]+=' | grep -vE '^declare -x (PATH|HOME|PWD|OLDPWD|SHELL|USER|TMPDIR|LD_[A-Z_]+|BASH[A-Z_]*|BATS[A-Z_]*)=' > "${WORK}/env"
    docker exec "${SCRIPT_CONTAINER}" bash -c ". '${WORK}/env'; PATH='${WORK}/bin':\$PATH; exec bash '${WORK}/$1'"
}
