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
# The base images of what we publish (#1527): without compilers and libraries
# the components don't use, and with the license texts of their packages.

bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."

# shipped_base <Dockerfile>: the image the last stage starts from, ARG defaults put in
shipped_base() {
    awk '/^ARG [A-Za-z_]+=/ && !from { split(substr($0, 5), kv, "="); arg[kv[1]] = kv[2] }
         /^FROM / { from = 1; base = $2; for (name in arg) gsub("\\$\\{" name "\\}", arg[name], base) }
         END { print base }' "$1"
}

@test "kafka-bridge and the services operator ship on slim images" {
    [ "$(shipped_base "${ROOT}/KafkaBridge/Dockerfile")" = "node:24-slim" ]
    [ "$(shipped_base "${ROOT}/FlinkSqlServicesOperator/Dockerfile")" = "python:3.12-slim" ]
}

@test "no published image ships on Alpine, whose packages bring no license text" {
    for dockerfile in $(git -C "${ROOT}" ls-files '*Dockerfile'); do
        base="$(shipped_base "${ROOT}/${dockerfile}")"
        [[ "${base}" != *alpine* ]] || { echo "${dockerfile}: ${base}"; false; }
    done
}

@test "Fuseki's image uses no tool of Alpine" {
    run ! grep -nE '\b(apk|addgroup|adduser)\b' "${ROOT}/Fuseki/Dockerfile"
}

# updates_after <Dockerfile> <base>: the stage of <base> brings its packages to the current release
updates_after() {
    awk -v base="$2" '$1 == "FROM" { on = index($2, base) == 1 } on && /microdnf -y update|dnf .*--installroot.* update/ { found = 1 } END { exit !found }' "$1"
}

@test "the images on Red Hat's base bring its packages to the current release, whose sources are published" {
    updates_after "${ROOT}/DebeziumPostgresConnector/Dockerfile" quay.io/strimzi/kafka
    updates_after "${ROOT}/images/scorpio-all-in-one-runner.Dockerfile" eclipse-temurin
    updates_after "${ROOT}/Keycloak/Dockerfile" registry.access.redhat.com/ubi9/ubi
    # and Keycloak's image takes the updated files
    grep -q '^COPY --from=keycloak-update /out/ /$' "${ROOT}/Keycloak/Dockerfile"
}

@test "the Debezium image runs as Strimzi's user again after the update" {
    [ "$(awk '$1 == "USER" { user = $2 } END { print user }' "${ROOT}/DebeziumPostgresConnector/Dockerfile")" = 1001 ]
}

@test "the platform builds Scorpio's image from this repository's Dockerfile, and finishes it with it" {
    grep -q 'images/scorpio-all-in-one-runner.Dockerfile' "${ROOT}/test/build-local-platform.sh"
    # shellcheck disable=SC2016  # the variable's name, literally
    [ "$(grep -c '"$SCORPIO_DOCKERFILE"' "${ROOT}/test/build-local-platform.sh")" -eq 2 ]
}
