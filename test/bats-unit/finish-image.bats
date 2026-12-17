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
# License files and labels of the published images (#1527): what
# test/finish-image.sh gives an image, with a stand-in for docker, and what
# test/check-images.sh asks of one. Build runs both on the real images.

# literal text; bats runs each test in a subshell
# shellcheck disable=SC2016,SC2030,SC2031,SC2089,SC2090
bats_require_minimum_version 1.5.0

ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
FINISH="${ROOT}/test/finish-image.sh"

setup() {
    W="${BATS_TEST_TMPDIR}"
    cd "${W}" || return 1
    mkdir -p bin other
    export CALLS="${W}/calls" SEEN="${W}/seen" OWN='["a","b","c"]' LOCAL='' REGISTRY='["a","b"]' IMAGE_VERSION=v1.2.3
    : > "${CALLS}"
    cat > bin/docker <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "${CALLS}"
case "$1 $2" in
    "image inspect")
        case "$*" in
            *"x/"*Layers*) echo "${OWN}" ;;
            *Layers*) [ -n "${LOCAL}" ] && echo "${LOCAL}" ;;
            *RepoDigests*) printf 'mirror/node@sha256:other\nnode@sha256:local\n' ;;
        esac ;;
    "buildx imagetools")
        [ -n "${REGISTRY}" ] || exit 1
        case "$*" in
            *Manifest*) echo '{"digest":"sha256:registry"}' ;;
            *) echo "{\"linux/amd64\":{\"rootfs\":{\"diff_ids\":${REGISTRY}}},\"linux/arm64\":{}}" ;;
        esac ;;
    "build "*)
        rm -rf "${SEEN}"
        cp -r "${!#}" "${SEEN}" ;;
esac
STUB
    cat > bin/docker-compose <<'STUB'
#!/usr/bin/env bash
jq -n --arg p "${DOCKER_PREFIX}" --arg r "${PWD}" '{services: {
    a: {image: ($p + "/kafka-bridge:t"), build: {context: ($r + "/KafkaBridge"), dockerfile: "Dockerfile"}},
    b: {image: ($p + "/kms-deployer:t"), build: {context: $r, dockerfile: "semantic-model/kms-deployer/Dockerfile"}}}}'
STUB
    chmod +x bin/*
    export PATH="${W}/bin:${PATH}"
    git -C other init -q
    echo 'their license' > other/LICENSE
    git -C other add LICENSE
    git -C other -c user.name=t -c user.email=t@example.org -c commit.gpgsign=false commit -qm t
    printf 'FROM node:24\n' > Dockerfile
}

# other_image [<Dockerfile>]: an image of another project
other_image() { bash "${FINISH}" x/scorpio:t "${1:-Dockerfile}" "${W}/other" https://example.org/other BSD-3-Clause; }
built_with() { grep -- '^build ' "${CALLS}" | grep -qF -- "--build-arg $1"; }

@test "every image of docker-compose.yml gets our license files and labels" {
    DOCKER_PREFIX=x run -0 bash "${FINISH}" --compose
    [ "$(grep -c '^build ' "${CALLS}")" -eq 2 ]
    for image in x/kafka-bridge:t x/kms-deployer:t; do grep -qE "^build -q -t ${image} .*IMAGE=${image} " "${CALLS}"; done
    for file in LICENSE NOTICE THIRD-PARTY-LICENSES.md; do cmp "${ROOT}/${file}" "${SEEN}/licenses/${file}"; done
    cmp "${ROOT}/images/README.md" "${SEEN}/licenses/README.md"
    built_with "LICENSES=Apache-2.0"
    built_with "REVISION=$(git -C "${ROOT}" rev-parse HEAD)"
    built_with "VERSION=v1.2.3"
}

@test "an image of another project gets its license, commit and address, not ours" {
    run -0 other_image
    cmp other/LICENSE "${SEEN}/licenses/LICENSE"
    [ "$(find "${SEEN}/licenses" -type f | wc -l)" -eq 2 ]
    built_with "LICENSES=BSD-3-Clause"
    built_with "SOURCE=https://example.org/other"
    built_with "REVISION=$(git -C other rev-parse HEAD)"
}

@test "the base image is the one the last stage starts from" {
    cat > Dockerfile <<'DOCKERFILE'
ARG JAVA=21
ARG BASE=temurin:${JAVA}-jre
FROM maven:3 AS build
ARG BASE=not-this-one
FROM --platform=linux/amd64 flink:1.20 as flink
FROM flink
COPY --from=build /a /a
DOCKERFILE
    run -0 other_image
    built_with "BASE_NAME=flink:1.20"
    printf 'ARG V=26\nFROM alpine:3 AS b\nFROM quay.io/keycloak/keycloak:${V}\n' > Dockerfile
    run -0 other_image
    built_with "BASE_NAME=quay.io/keycloak/keycloak:26"
}

@test "a base image that can't be told is an error" {
    printf 'ARG BASE\nFROM ${BASE}\n' > Dockerfile
    run ! other_image
    [[ "${output}" == *"no base image found"* ]]
    run ! grep '^build ' "${CALLS}"
}

@test "the digest is the one of the base the image was built on" {
    run -0 other_image
    built_with "BASE_DIGEST=sha256:registry"
    : > "${CALLS}"
    LOCAL='["a"]' run -0 other_image
    built_with "BASE_DIGEST=sha256:local"
}

@test "a base tag that has moved, or a registry that is down: no digest, and a warning" {
    for REGISTRY in '["z"]' '[]' ''; do
        export REGISTRY LOCAL='["y"]'
        : > "${CALLS}"
        run -0 other_image
        [[ "${output}" == *"warning: x/scorpio:t: node:24 "* ]]
        built_with "BASE_DIGEST= "
    done
}

@test "a compose file without images is an error" {
    printf '#!/bin/sh\necho "{\\"services\\":{}}"\n' > bin/docker-compose
    run ! bash "${FINISH}" --compose
}

@test "check-images names what an image lacks" {
    cat > bin/docker <<'STUB'
#!/usr/bin/env bash
case "$1" in
    image) echo '{"Labels":{"org.opencontainers.image.source":"https://github.com/IndustryFusion/DigitalTwin","org.opencontainers.image.licenses":"Apache-2.0","org.opencontainers.image.revision":"1","org.opencontainers.image.version":"v1","org.opencontainers.image.base.name":"node:24","org.opencontainers.image.base.digest":"'"${DIGEST}"'"}}' ;;
    create) echo container1 ;;
    cp) tar -c -C "${FILES}" licenses ;;
esac
STUB
    mkdir -p full/licenses less/licenses
    touch full/licenses/{LICENSE,NOTICE,README.md,THIRD-PARTY-LICENSES.md} less/licenses/{LICENSE,README.md}
    FILES=full DIGEST=sha256:1 run -0 bash "${ROOT}/test/check-images.sh" x/a:t
    FILES=less DIGEST='' run -1 bash "${ROOT}/test/check-images.sh" x/a:t
    [[ "${output}" == *"x/a:t has no label org.opencontainers.image.base.digest"* ]]
    [[ "${output}" == *"x/a:t has no /licenses/NOTICE"* ]]
    [[ "${output}" != *"/licenses/LICENSE"* ]]
}
