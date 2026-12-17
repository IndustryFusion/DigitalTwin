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
# test/build-local-platform.sh fails as soon as an image build or push fails,
# naming what failed, instead of ending successfully and letting the install
# fail later on image pulls (gh-1015). Removing an old Scorpio checkout may
# still fail. The whole script runs against stubs for docker-compose, docker,
# git, rm and yq; each stub fails on request.

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."
SCRIPT="${BUILD_LOCAL_PLATFORM:-${REPO}/test/build-local-platform.sh}"

setup() {
    W="${BATS_TEST_TMPDIR}/ws"
    T="${W}/DigitalTwin"
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${T}/test" "${T}/helm/airgap-deployment" "${BIN}" "${BATS_TEST_TMPDIR}/home"
    cp "${SCRIPT}" "${T}/test/build-local-platform.sh"
    # its own tests are in finish-image.bats
    # shellcheck disable=SC2016
    printf '#!/bin/sh\necho "finish-image $DOCKER_PREFIX $*" >> "%s"\ncase "${FINISH_FAIL:+$1}" in ?*) case "$1" in "$FINISH_FAIL"*) exit 1 ;; esac ;; esac\n' "${LOG}" > "${T}/test/finish-image.sh"
    cp "${REPO}/helm/env.sh" "${T}/helm/"
    touch "${T}/helm/common.yaml"
    echo "DOCKER_TAG=v9.9" > "${T}/.env"
    : > "${LOG}"

    printf '#!/bin/sh\necho "yq $*" >> "%s"\n' "${LOG}" > "${BIN}/yq"
    cat > "${BIN}/docker-compose" <<EOF
#!/bin/sh
echo "docker-compose \$*" >> "${LOG}"
# like docker-compose, take DOCKER_TAG from the .env of the directory it runs in
. ./.env
case "\$1" in
    build) [ -z "\${COMPOSE_BUILD_FAIL:-}" ] || { echo "target keycloak: failed to solve" >&2; exit 17; } ;;
    push) [ -z "\${COMPOSE_PUSH_FAIL:-}" ] || { echo "push of keycloak denied" >&2; exit 1; } ;;
    config) printf '%s\n' "\${DOCKER_PREFIX}/flink-sql-gateway:\${DOCKER_TAG}" "\${DOCKER_PREFIX}/keycloak:\${DOCKER_TAG}" ;;
esac
EOF
    cat > "${BIN}/docker" <<EOF
#!/bin/sh
echo "docker \$*" >> "${LOG}"
case "\$1" in
    image) case "\$3" in *keycloak*) exit 1 ;; esac ;;
    run) [ -z "\${MVN_FAIL:-}" ] || exit 1 ;;
    images) printf '%s\n' \${SCORPIO_IMAGES-ibn40/scorpio-all-in-one-runner:v9.9 other/thing:v9.9} ;;
    tag) [ -z "\${TAG_FAIL:-}" ] || exit 1 ;;
    push) [ -z "\${PUSH_FAIL:-}" ] || exit 1 ;;
esac
EOF
    cat > "${BIN}/git" <<EOF
#!/bin/sh
echo "git \$*" >> "${LOG}"
if [ "\$1" = clone ]; then
    [ -z "\${CLONE_FAIL:-}" ] || exit 128
    mkdir -p ScorpioBroker
fi
EOF
    # removing the old checkout fails on request; any other rm is the real one
    cat > "${BIN}/rm" <<EOF
#!/bin/sh
if [ "\$*" = "-rf ScorpioBroker" ] && [ -n "\${RM_FAIL:-}" ]; then
    echo "rm: cannot remove 'ScorpioBroker': Permission denied" >&2
    exit 1
fi
exec /bin/rm "\$@"
EOF
    chmod +x "${BIN}"/*
}

build() {
    run env PATH="${BIN}:${PATH}" HOME="${BATS_TEST_TMPDIR}/home" bash -c "cd '${T}/test' && bash build-local-platform.sh"
    echo "$output"
}

@test "a build where every step succeeds pushes the Scorpio image and succeeds" {
    build
    [ "$status" -eq 0 ]
    grep -q "^docker push k3d-iff.localhost:12345/ibn40/scorpio-all-in-one-runner:v9.9$" "${LOG}"
}

@test "a failed docker-compose build ends the script and names the image not built" {
    COMPOSE_BUILD_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"docker-compose build failed"*"k3d-iff.localhost:12345/ibn40/keycloak:v9.9"* ]]
    [[ "$output" != *"flink-sql-gateway:v9.9 "* ]]
    [ "$(grep -c "^git clone" "${LOG}")" -eq 0 ]
}

@test "every image gets its license files and labels before it is pushed" {
    build
    [ "$status" -eq 0 ]
    steps="$(grep -E "^(finish-image|docker-compose push|docker push)" "${LOG}")"
    [[ "${steps}" == "finish-image k3d-iff.localhost:12345/ibn40 --compose"*"docker-compose push"*"finish-image "*" ibn40/scorpio-all-in-one-runner:v9.9 "*"BSD-3-Clause"*"docker push"* ]]
}

@test "license files or labels that can't be added end the script" {
    FINISH_FAIL=--compose build
    [ "$status" -ne 0 ]
    [[ "$output" == *"adding /licenses and the labels to the images failed"* ]]
    [ "$(grep -c "^docker-compose push" "${LOG}")" -eq 0 ]
    FINISH_FAIL=ibn40/scorpio build
    [ "$status" -ne 0 ]
    [ "$(grep -c "^docker push" "${LOG}")" -eq 0 ]
}

@test "a failed docker-compose push ends the script" {
    COMPOSE_PUSH_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"docker-compose push"*"failed"* ]]
    [ "$(grep -c "^git clone" "${LOG}")" -eq 0 ]
}

@test "a failed clone of ScorpioBroker ends the script" {
    CLONE_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"cloning ScorpioBroker failed"* ]]
}

@test "a failed Maven build of Scorpio ends the script" {
    MVN_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"Maven build of Scorpio failed"* ]]
}

@test "a failed tag of the Scorpio image ends the script and names the image" {
    TAG_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"docker tag ibn40/scorpio-all-in-one-runner:v9.9"*"failed"* ]]
    [ "$(grep -c "^docker push" "${LOG}")" -eq 0 ]
}

@test "a failed push of the Scorpio image ends the script and names the image" {
    PUSH_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"docker push k3d-iff.localhost:12345/ibn40/scorpio-all-in-one-runner:v9.9 failed"* ]]
}

@test "no Scorpio image to push ends the script" {
    SCORPIO_IMAGES="other/thing:v9.9" build
    [ "$status" -ne 0 ]
    [[ "$output" == *"no ibn40 Scorpio image"* ]]
}

@test "removing an old Scorpio checkout may fail" {
    RM_FAIL=1 build
    [ "$status" -eq 0 ]
    [[ "$output" == *"cannot remove 'ScorpioBroker'"* ]]
    grep -q "^docker push k3d-iff.localhost:12345/ibn40/scorpio-all-in-one-runner:v9.9$" "${LOG}"
}
