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
# How the platform's images are built and published (#1527, point 3): the bake
# file test/platform-bake.py writes, the builder, the move of the images
# between runners, and the copy to Docker Hub. Against stand-ins for docker,
# skopeo and crane; the K8s e2e and the nightly are the real runs.

# shellcheck disable=SC2030,SC2031,SC2016  # bats runs each test in a subshell; literal text
bats_require_minimum_version 1.5.0

ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"

setup() {
    W="${BATS_TEST_TMPDIR}"
    mkdir -p "${W}/bin" "${W}/licenses"
    export CALLS="${W}/calls" PATH="${W}/bin:${PATH}" DOCKER_TAG=v9 LOCAL_REGISTRY=localhost:12345
    : > "${CALLS}"
    cat > "${W}/bin/docker" <<'STUB'
#!/usr/bin/env bash
echo "docker $*" >> "${CALLS}"
if [ "$1" = compose ] && [[ " $* " == *" --images "* ]]; then
    printf '%s/kafka-bridge:%s\n%s/fuseki:%s\n' "${DOCKER_PREFIX:-x}" "${DOCKER_TAG:-x}" "${DOCKER_PREFIX:-x}" "${DOCKER_TAG:-x}"; exit 0
fi
case "$1 $2" in
    "compose config")
        root="$(pwd)"
        jq -n --arg r "${root}" '{services: {
            "kafka-bridge": {image: "ibn40/kafka-bridge:v9", build: {context: ($r + "/KafkaBridge"), dockerfile: "Dockerfile"}},
            fuseki: {image: "ibn40/fuseki:v9", build: {context: ($r + "/Fuseki"), dockerfile: "Dockerfile", args: {JAVA_IMAGE: "temurin:21-jre"}}}}}' ;;
    "buildx imagetools") echo '{"digest": "sha256:'"$(printf '%s' "$5" | sha256sum | cut -c1-12)"'"}' ;;
    "buildx inspect") [ -n "${BUILDER_EXISTS:-}" ] || [ -n "${CREATED:-}" ] || [ -f "${CALLS}.created" ] ;;
    "buildx create") touch "${CALLS}.created" ;;
esac
STUB
    chmod +x "${W}/bin/docker"
}

bake() { python3 "${ROOT}/test/platform-bake.py" --licenses "${W}/licenses" "$@"; }

@test "every image gets a target of its own build and a linked last step with the labels" {
    run -0 bake
    echo "${output}"
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    [ "$(jq -r '.group.default.targets|join(" ")' <<< "${json}")" = "fuseki kafka-bridge" ]
    [ "$(jq -r '.target["kafka-bridge"].contexts.app' <<< "${json}")" = "target:kafka-bridge-app" ]
    [ "$(jq -r '.target["kafka-bridge"].tags[0]' <<< "${json}")" = "localhost:12345/ibn40/kafka-bridge:v9" ]
    [ "$(jq -r '.target["kafka-bridge"].args.LICENSES' <<< "${json}")" = "Apache-2.0" ]
    [ "$(jq -r '.target["kafka-bridge"].args.REVISION' <<< "${json}")" = "$(git -C "${ROOT}" rev-parse HEAD)" ]
    jq -e '.target["kafka-bridge"].attest | index("type=provenance,mode=max")' <<< "${json}" > /dev/null
    jq -e '.target["kafka-bridge"].attest[0] | test("^type=sbom,generator=docker/buildkit-syft-scanner@sha256:[0-9a-f]{64}$")' <<< "${json}" > /dev/null
    for file in LICENSE NOTICE THIRD-PARTY-LICENSES.md README.md; do cmp -s "${W}/licenses/kafka-bridge/licenses/${file}" "${ROOT}/${file}" || [ "${file}" = README.md ]; done
}

@test "the base is pinned to the digest the label names, build args included" {
    run -0 bake
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    base="$(jq -r '.target["kafka-bridge"].args.BASE_NAME' <<< "${json}")"
    digest="$(jq -r '.target["kafka-bridge"].args.BASE_DIGEST' <<< "${json}")"
    [ "${base}" = "$(awk '$1 == "FROM" { b = $2 } END { print b }' "${ROOT}/KafkaBridge/Dockerfile")" ]
    [ "$(jq -r --arg b "${base}" '.target["kafka-bridge-app"].contexts[$b]' <<< "${json}")" = "docker-image://${base}@${digest}" ]
    [ "$(jq -r '.target.fuseki.args.BASE_NAME' <<< "${json}")" = "temurin:21-jre" ]
}

@test "Scorpio's image has its own license, commit and address" {
    mkdir -p "${W}/scorpio/AllInOneRunner"
    echo "BSD 3-Clause, NEC" > "${W}/scorpio/LICENSE"
    git -C "${W}/scorpio" init -q
    git -C "${W}/scorpio" add LICENSE
    git -C "${W}/scorpio" -c user.name=t -c user.email=t@example.org -c commit.gpgsign=false commit -qm t
    run -0 bake --scorpio "${W}/scorpio"
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    [ "$(jq -r '.target["scorpio-all-in-one-runner"].args.LICENSES' <<< "${json}")" = "BSD-3-Clause" ]
    [ "$(jq -r '.target["scorpio-all-in-one-runner"].args.SOURCE' <<< "${json}")" = "https://github.com/IndustryFusion/ScorpioBroker" ]
    [ "$(jq -r '.target["scorpio-all-in-one-runner"].args.REVISION' <<< "${json}")" = "$(git -C "${W}/scorpio" rev-parse HEAD)" ]
    [ "$(jq -r '.target["scorpio-all-in-one-runner-app"].dockerfile' <<< "${json}")" = "${ROOT}/images/scorpio-all-in-one-runner.Dockerfile" ]
    cmp "${W}/scorpio/LICENSE" "${W}/licenses/scorpio-all-in-one-runner/licenses/LICENSE"
    [ ! -e "${W}/licenses/scorpio-all-in-one-runner/licenses/NOTICE" ]
}

@test "for docker the bake loads, without SBOM and provenance" {
    run -0 bake --output docker --no-attest
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    [ "$(jq -r '.target["kafka-bridge"].output[0]' <<< "${json}")" = "type=docker" ]
    [ "$(jq -r '.target["kafka-bridge"].attest // "none"' <<< "${json}")" = "none" ]
}

@test "the builder is created once, with the host's network and proxy" {
    HTTPS_PROXY=http://proxy:3128 run -0 bash "${ROOT}/test/platform-builder.sh"
    # the name on stdout, the buildx version in the log (stderr)
    [ "${lines[-1]}" = iff-platform ]
    [[ "${output}" == *"platform-builder: "* ]]
    grep -q "^docker buildx version" "${CALLS}"
    grep -q "^docker buildx create --name iff-platform --driver docker-container --driver-opt network=host --driver-opt env.HTTPS_PROXY=http://proxy:3128" "${CALLS}"
    run -0 bash "${ROOT}/test/platform-builder.sh"
    [ "$(grep -c '^docker buildx create' "${CALLS}")" -eq 1 ]
}

# crane: a stand-in that records copies; DIGEST_OF_<tag> overrides a digest
crane_stub() {
    cat > "${W}/bin/crane" <<'STUB'
#!/usr/bin/env bash
echo "crane $*" >> "${CALLS}"
case "$1" in
    digest) ref="${!#}"; tag="${ref##*:}"; var="DIGEST_OF_${tag//[^a-zA-Z0-9]/_}"; echo "${!var:-sha256:same}" ;;
    copy) [ -z "${COPY_FAIL:-}" ] || exit 1 ;;
esac
STUB
    chmod +x "${W}/bin/crane"
}

@test "publishing copies every image from the local registry, by digest, under each tag" {
    crane_stub
    run -0 bash "${ROOT}/.github/scripts/publish-images.sh" nightly-2026-12-19 latest
    [ "$(grep -c '^crane copy' "${CALLS}")" -eq 6 ]
    grep -qx "crane copy localhost:12345/ibn40/kafka-bridge:v0.10 docker.io/ibn40/kafka-bridge:nightly-2026-12-19" "${CALLS}"
    grep -qx "crane copy localhost:12345/ibn40/scorpio-all-in-one-runner:v0.10 docker.io/ibn40/scorpio-all-in-one-runner:latest" "${CALLS}"
    [[ "$(tail -1 <<< "${output}")" == "docker.io/ibn40/kafka-bridge:nightly-2026-12-19 docker.io/ibn40/kafka-bridge:latest"* ]]
    # nothing toward Docker Hub may fall back to plain HTTP
    run ! grep -E -- "--insecure.*docker\.io|docker\.io.*--insecure" "${CALLS}"
}

@test "a published image with another digest stops the publishing" {
    crane_stub
    DIGEST_OF_latest=sha256:other run ! bash "${ROOT}/.github/scripts/publish-images.sh" latest
    [[ "${output}" == *"has another digest than"* ]]
    [ "$(grep -c '^crane copy' "${CALLS}")" -eq 1 ]
}

@test "a throwaway registry on localhost is reached without TLS, Docker Hub with it" {
    crane_stub
    PUBLISH_REGISTRY=localhost:5001 run -0 bash "${ROOT}/.github/scripts/publish-images.sh" trial
    grep -qx "crane copy --insecure localhost:12345/ibn40/kafka-bridge:v0.10 localhost:5001/ibn40/kafka-bridge:trial" "${CALLS}"
    grep -qx "crane digest --insecure localhost:5001/ibn40/kafka-bridge:trial" "${CALLS}"
    : > "${CALLS}"
    run -0 bash "${ROOT}/.github/scripts/publish-images.sh" latest
    grep -qx "crane digest docker.io/ibn40/kafka-bridge:latest" "${CALLS}"
    # no call at all carries --insecure when the target isn't on this machine
    run ! grep -- "--insecure" "${CALLS}"
}

@test "the images move between runners whole, as an OCI layout" {
    cat > "${W}/bin/skopeo" <<'STUB'
#!/usr/bin/env bash
echo "skopeo $*" >> "${CALLS}"
for arg in "$@"; do case "${arg}" in oci:*) dir="${arg#oci:}"; dir="${dir%%:*}"; ref="${arg#oci:"${dir}":}" ;; esac; done
if [ "$2" = -q ] && [[ "${!#}" == oci:* ]]; then
    mkdir -p "${dir}"; [ -f "${dir}/index.json" ] || echo '{"manifests": []}' > "${dir}/index.json"
    jq --arg r "${ref}" '.manifests += [{annotations: {"org.opencontainers.image.ref.name": $r}}]' "${dir}/index.json" > "${dir}/i" && mv "${dir}/i" "${dir}/index.json"
fi
STUB
    chmod +x "${W}/bin/skopeo"
    run -0 bash "${ROOT}/test/platform-images.sh" save "${W}/images.tar.zst"
    grep -qx "skopeo copy -q --all --src-tls-verify=false docker://localhost:12345/ibn40/scorpio-all-in-one-runner:v0.10 oci:.*" <(sed 's#oci:[^ ]*#oci:.*#' "${CALLS}") || grep -q "docker://localhost:12345/ibn40/scorpio-all-in-one-runner:v0.10" "${CALLS}"
    : > "${CALLS}"
    run -0 bash "${ROOT}/test/platform-images.sh" load "${W}/images.tar.zst"
    [[ "${output}" == *"pushed 3 images to localhost:12345"* ]]
    grep -q -- "--all --dest-tls-verify=false oci:.*:ibn40/kafka-bridge:v0.10 docker://localhost:12345/ibn40/kafka-bridge:v0.10" "${CALLS}"
}
