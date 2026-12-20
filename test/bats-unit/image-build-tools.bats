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
# What the platform's images ship (#1527): no compiler and no -dev packages in the
# flink-sql-gateway, a supported Python, and Node.js packages exactly as their lock files pin
# them, without the development dependencies.

bats_require_minimum_version 1.5.0
ROOT="${BATS_TEST_DIRNAME}/../.."
GATEWAY="${ROOT}/FlinkSqlGateway/Dockerfile"

# shipped <Dockerfile>: the instructions after its last FROM, the stage that becomes the image
shipped() {
    awk '/^FROM /{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$1"
}

# stage <Dockerfile> <name>: the instructions of the stage named <name>
stage() {
    awk -v n="$2" 'tolower($0) ~ "^from .* as " tolower(n) "$" {on=1; next} /^FROM /{on=0} on' "$1"
}

@test "the gateway's shipped stage installs no build tools and takes Python from its build stage" {
    run ! grep -E 'build-essential|-dev\b|apt-get install' <<<"$(shipped "${GATEWAY}")"
    grep -q '^COPY --from=python /usr/local /usr/local' <<<"$(shipped "${GATEWAY}")"
    grep -q 'build-essential' <<<"$(stage "${GATEWAY}" python)"
    grep -q 'pip3 install --no-cache-dir --require-hashes -r /tmp/requirements.txt' <<<"$(stage "${GATEWAY}" python)"
}

@test "the gateway's build fails when a compiler, linker or make is in the shipped image" {
    grep -qE 'for tool in gcc g\+\+ cc c\+\+ make ld as; do if command -v' <<<"$(shipped "${GATEWAY}")"
}

@test "the gateway's Python is one PyFlink 1.20 supports, 3.11, and lint runs on it too" {
    grep -qE '^ARG PYTHON_VERSION=3\.11\.[0-9]+$' "${GATEWAY}"
    grep -qE '^FROM python:3\.11 as plint' "${GATEWAY}"
    run ! grep -E 'Python-3\.8|python:3\.8' "${GATEWAY}"
}

@test "no image of the platform runs npm install: each takes its lock file with npm ci" {
    run bash -c "grep -rlE '^RUN .*npm install( |$)' --include='Dockerfile*' --include='*.Dockerfile' '${ROOT}' | grep -v node_modules"
    [ -z "${output}" ]
}

@test "each Node.js image ships npm ci --omit=dev and fails its build on a development dependency" {
    for dockerfile in FlinkSqlGateway/Dockerfile KafkaBridge/Dockerfile NgsildAgent/Dockerfile; do
        last=$(shipped "${ROOT}/${dockerfile}")
        grep -q 'npm ci --omit=dev' <<<"${last}" || { echo "${dockerfile}: no npm ci --omit=dev"; return 1; }
        grep -q 'development dependencies in the image' <<<"${last}" || { echo "${dockerfile}: no check"; return 1; }
        grep -q 'package-lock.json' "${ROOT}/${dockerfile}" || [ "${dockerfile}" = NgsildAgent/Dockerfile ]
    done
}

@test "KafkaBridge ships only after its lint and tests passed in a stage of their own" {
    dockerfile="${ROOT}/KafkaBridge/Dockerfile"
    grep -q 'npm ci && npm run lint && npm run test' <<<"$(stage "${dockerfile}" test)"
    grep -q '^COPY --from=test /opt/tested' <<<"$(shipped "${dockerfile}")"
    run ! grep -E '^ADD test/|eslintrc' <<<"$(shipped "${dockerfile}")"
}
