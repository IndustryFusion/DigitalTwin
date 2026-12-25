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
# test/build-local-platform.sh fails as soon as a step fails, naming it,
# instead of ending successfully and letting the install fail later on image
# pulls (gh-1015). Since #1527 one bake builds every image with its license
# files, labels, SBOM and provenance, and pushes it to the cluster's registry.
# The script runs against stubs for docker, git, rm and the bake file
# generator; each stub fails on request.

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
    cp "${REPO}/helm/env.sh" "${T}/helm/"
    touch "${T}/helm/common.yaml"
    echo "DOCKER_TAG=v9.9" > "${T}/.env"
    : > "${LOG}"
    # the generator and the builder script have tests of their own
    cat > "${T}/test/platform-bake.py" <<BAKE
import os, sys
open("${LOG}", "a").write("platform-bake DOCKER_TAG=" + os.environ["DOCKER_TAG"] + " LOCAL_REGISTRY=" + os.environ["LOCAL_REGISTRY"] + " " + " ".join(sys.argv[1:]) + "\n")
if os.environ.get("BAKEFILE_FAIL"):
    sys.exit(1)
print('{"target": {}}')
BAKE
    printf '#!/bin/sh\necho "platform-builder" >> "%s"\necho iff-platform\n' "${LOG}" > "${T}/test/platform-builder.sh"
    printf '#!/bin/sh\necho "yq $*" >> "%s"\n' "${LOG}" > "${BIN}/yq"
    cat > "${BIN}/docker" <<DOCKER
#!/bin/sh
echo "docker \$*" >> "${LOG}"
case "\$1 \$2" in
    "run "*) [ -z "\${MVN_FAIL:-}" ] || exit 1 ;;
    "buildx bake")
        case " \$* " in
            *" --help "*) [ -n "\${OLD_BUILDX:-}" ] && echo "Usage: docker buildx bake [OPTIONS]" || echo "      --allow stringArray" ; exit 0 ;;
        esac
        [ -z "\${BAKE_FAIL:-}" ] || { echo "target keycloak: failed to solve" >&2; exit 1; } ;;
esac
DOCKER
    cat > "${BIN}/git" <<GIT
#!/bin/sh
echo "git \$*" >> "${LOG}"
if [ "\$1" = clone ]; then
    [ -z "\${CLONE_FAIL:-}" ] || exit 128
    mkdir -p ScorpioBroker
fi
GIT
    # removing the old checkout fails on request; any other rm is the real one
    cat > "${BIN}/rm" <<RM
#!/bin/sh
if [ "\$*" = "-rf ScorpioBroker" ] && [ -n "\${RM_FAIL:-}" ]; then
    echo "rm: cannot remove 'ScorpioBroker': Permission denied" >&2
    exit 1
fi
exec /bin/rm "\$@"
RM
    chmod +x "${BIN}"/docker "${BIN}"/git "${BIN}"/rm "${BIN}"/yq
}

build() {
    run env PATH="${BIN}:${PATH}" HOME="${BATS_TEST_TMPDIR}/home" bash -c "cd '${T}/test' && bash build-local-platform.sh"
    echo "$output"
}

@test "Scorpio's application, then one bake of every image on the platform's builder" {
    build
    [ "$status" -eq 0 ]
    steps="$(grep -E "^(docker run|platform-builder|platform-bake|docker buildx bake)" "${LOG}" | cut -d' ' -f1-3)"
    [[ "${steps}" == "docker run --rm"*"platform-builder"*"platform-bake DOCKER_TAG=v9.9 LOCAL_REGISTRY=localhost:12345"*"docker buildx bake"* ]]
    grep -qE "^platform-bake .* --scorpio \.\./\.\./ScorpioBroker$" "${LOG}"
    grep -qE "^docker buildx bake --builder iff-platform -f " "${LOG}"
    # only what it reads outside the working directory, not the whole check off
    bake="$(grep "^docker buildx bake" "${LOG}")"
    [[ "${bake}" == *"--allow fs.read=${T} "* ]]
    [[ "${bake}" == *"--allow fs.read=${W}/ScorpioBroker "* ]]
    [ "$(grep -o -- '--allow fs.read=' <<< "${bake}" | wc -l)" -eq 3 ]
    [[ "${bake}" != *"ENTITLEMENTS"* ]]
}

@test "an older buildx, which knows no --allow, bakes without it" {
    OLD_BUILDX=1 build
    [ "$status" -eq 0 ]
    bake="$(grep "^docker buildx bake --builder" "${LOG}")"
    [[ "${bake}" == "docker buildx bake --builder iff-platform -f "* ]]
    [[ "${bake}" != *"--allow"* ]]
}

@test "nothing is tagged or pushed from the local docker store" {
    build
    [ "$status" -eq 0 ]
    run ! grep -E "^docker (tag|push|build )|docker-compose" "${LOG}"
}

@test "a builder of the environment is used as it is" {
    BUILDX_BUILDER=ci-builder build
    [ "$status" -eq 0 ]
    grep -q "^docker buildx bake --builder ci-builder " "${LOG}"
    run ! grep -q "^platform-builder" "${LOG}"
}

@test "a failed bake ends the script" {
    BAKE_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"the build of the images failed"* ]]
}

@test "a bake file that can't be written ends the script before the build" {
    BAKEFILE_FAIL=1 build
    [ "$status" -ne 0 ]
    [[ "$output" == *"the bake file of the images could not be written"* ]]
    run ! grep -q "^docker buildx bake" "${LOG}"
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
    run ! grep -q "^docker buildx bake" "${LOG}"
}

@test "removing an old Scorpio checkout may fail" {
    RM_FAIL=1 build
    [ "$status" -eq 0 ]
    [[ "$output" == *"cannot remove 'ScorpioBroker'"* ]]
    grep -q "^docker buildx bake" "${LOG}"
}
