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
# The local tag the scripts build and publish from: the version in .env
ENV_TAG="$(sed -n 's/^DOCKER_TAG=//p' "${ROOT}/.env")"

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
            "flink-sql-gateway": {image: "ibn40/flink-sql-gateway:v9", build: {context: ($r + "/FlinkSqlGateway"), dockerfile: "Dockerfile"}},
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
    [ "$(jq -r '.group.default.targets|join(" ")' <<< "${json}")" = "flink-sql-gateway fuseki kafka-bridge" ]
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

@test "every image a stage starts from or copies from is found, stages and scratch left out" {
    cat > "${W}/Dockerfile" <<'DOCKERFILE'
ARG BASE=flink:1.20.4
FROM python:3.11 AS lint
FROM ${BASE} AS flink
FROM flink AS python
FROM eclipse-temurin:11-jdk AS jar
COPY --from=flink /opt/flink/lib /lib
FROM scratch AS empty
FROM flink
COPY --from=python /usr/local /usr/local
COPY --from=jar /a.jar /opt/a.jar
COPY --from=ghcr.io/example/tool:1 /tool /usr/bin/tool
DOCKERFILE
    run -0 python3 -c 'import importlib.util, sys
script, dockerfile = sys.argv[1:3]
spec = importlib.util.spec_from_file_location("pb", script); m = importlib.util.module_from_spec(spec); sys.argv = ["x"]; spec.loader.exec_module(m)
print(" ".join(m.bases_of(dockerfile)))' "${ROOT}/test/platform-bake.py" "${W}/Dockerfile"
    [ "${output}" = "python:3.11 flink:1.20.4 eclipse-temurin:11-jdk ghcr.io/example/tool:1" ]
}

@test "every base of every stage is pinned by its digest, in the images of this repository" {
    run -0 python3 -c 'import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("pb", sys.argv[1]); m = importlib.util.module_from_spec(spec); sys.argv = ["x"]; spec.loader.exec_module(m)
root = os.path.dirname(os.path.dirname(os.path.abspath(spec.origin)))
for d in sorted(os.listdir(root)):
    f = os.path.join(root, d, "Dockerfile")
    if os.path.isfile(f):
        bases = m.bases_of(f)
        assert m.base_of(f) in bases, f
        print(d, len(bases))' "${ROOT}/test/platform-bake.py"
    [[ "${output}" == *"FlinkSqlGateway 4"* ]]
    run -0 bake
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    # kafka-bridge: both stages start from the same image, pinned once
    [ "$(jq -r '.target["kafka-bridge-app"].contexts | length' <<< "${json}")" -eq 1 ]
    # the gateway: the Python, the linters and the jar of its build stages ship too, so all four bases are pinned
    [ "$(jq -r '.target["flink-sql-gateway-app"].contexts | keys | join(" ")' <<< "${json}")" = \
        "eclipse-temurin:11-jdk flink:1.20.4 node:24 python:3.11" ]
    jq -e '.target["kafka-bridge-app"].contexts | to_entries | all(.value | test("^docker-image://.+@sha256:[0-9a-f]+$"))' <<< "${json}" > /dev/null
}

# scorpio_jars: Scorpio's application as its build leaves it, three jars: two carry the same NOTICE, one
# declares its license in its pom, one has no Maven metadata
scorpio_jars() {
    python3 - "${W}/scorpio/AllInOneRunner/target/quarkus-app" <<'PY'
import os, sys, zipfile
app = sys.argv[1]
def jar(rel, files):
    os.makedirs(os.path.dirname(os.path.join(app, rel)), exist_ok=True)
    with zipfile.ZipFile(os.path.join(app, rel), 'w') as z:
        for name, text in files.items():
            z.writestr(name, text)
notice = 'Apache Commons Lang\nCopyright 2001-2024 The Apache Software Foundation\n'
pom = '<project><licenses><license><name>Apache-2.0</name></license></licenses></project>'
jar('lib/main/commons-lang3.jar', {'META-INF/NOTICE.txt': notice,
    'META-INF/maven/org.apache.commons/commons-lang3/pom.properties': 'groupId=org.apache.commons\nartifactId=commons-lang3\nversion=3.14.0\n',
    'META-INF/maven/org.apache.commons/commons-lang3/pom.xml': pom})
jar('lib/main/commons-lang3-shaded.jar', {'META-INF/NOTICE': notice})
jar('quarkus-run.jar', {'META-INF/MANIFEST.MF': 'Manifest-Version: 1.0\n'})
PY
}

@test "an image gets the license files of what its packages carry, others don't" {
    run -0 bake
    [ -s "${W}/licenses/flink-sql-gateway/licenses/BUNDLED-AND-DUAL-LICENSES.md" ]
    cmp "${ROOT}/images/licenses/flink-sql-gateway/libquadmath-COPYING.LIB" "${W}/licenses/flink-sql-gateway/licenses/libquadmath-COPYING.LIB"
    [ ! -e "${W}/licenses/kafka-bridge/licenses/BUNDLED-AND-DUAL-LICENSES.md" ]
}

@test "every directory of images/licenses belongs to an image of docker-compose.yml" {
    for dir in "${ROOT}"/images/licenses/*/; do
        name="$(basename "${dir}")"
        grep -qE "^  ${name}:" "${ROOT}/docker-compose.yml" || { echo "images/licenses/${name}: no such image"; false; }
        [ -s "${dir}/BUNDLED-AND-DUAL-LICENSES.md" ]
    done
}

@test "the README names the source image of the tag the images are published under" {
    IMAGE_TAG=nightly-2026-12-22 run -0 bake
    json="$(sed -n '/^{/,$p' <<< "${output}")"
    [ "$(jq -r '.target["kafka-bridge"].args.VERSION' <<< "${json}")" = nightly-2026-12-22 ]
    readme="${W}/licenses/kafka-bridge/licenses/README.md"
    grep -qxF '    id=$(docker create ibn40/digitaltwin-sources:nightly-2026-12-22 none)' "${readme}"
    grep -q 'a nightly, a test build' "${readme}"
    run ! grep -qE '<!-- /?sources|Each published image names' "${readme}"
    # the tag in the cluster's registry stays the platform's
    [ "$(jq -r '.target["kafka-bridge"].tags[0]' <<< "${json}")" = "localhost:12345/ibn40/kafka-bridge:v9" ]
}

@test "the README of a release names its source image, that of a build in between names none" {
    IMAGE_TAG=v1.0.0 run -0 bake
    grep -q 'digitaltwin-sources:v1.0.0 none' "${W}/licenses/fuseki/licenses/README.md"
    run ! grep -q 'test build' "${W}/licenses/fuseki/licenses/README.md"
    rm -rf "${W}/licenses"; mkdir "${W}/licenses"
    if git -C "${ROOT}" describe --tags --exact-match 2> /dev/null; then skip "this commit is a release"; fi
    run -0 bake
    grep -q 'outside a nightly or a release' "${W}/licenses/fuseki/licenses/README.md"
    run ! grep -q 'docker create' "${W}/licenses/fuseki/licenses/README.md"
}

@test "Scorpio's image has its own license, commit and address" {
    mkdir -p "${W}/scorpio/AllInOneRunner"
    scorpio_jars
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
    # its own NOTICE: the jars' notices, each once, after the jars that carry it
    notice="${W}/licenses/scorpio-all-in-one-runner/licenses/NOTICE"
    grep -q "^This image is built by IndustryFusion DigitalTwin from https://github.com/IndustryFusion/ScorpioBroker at $(git -C "${W}/scorpio" rev-parse HEAD)" "${notice}"
    [ "$(grep -c '^Copyright 2001-2024 The Apache Software Foundation$' "${notice}")" -eq 1 ]
    grep -qx "commons-lang3-shaded.jar, commons-lang3.jar" "${notice}"
    # its own list: every jar, with what its Maven metadata declares
    list="${W}/licenses/scorpio-all-in-one-runner/licenses/THIRD-PARTY-LICENSES.md"
    grep -qF "| org.apache.commons:commons-lang3 | 3.14.0 | Apache-2.0 | lib/main/commons-lang3.jar |" "${list}"
    grep -qF "| quarkus-run |  | not declared in the jar (no Maven metadata) | quarkus-run.jar |" "${list}"
    run ! cmp -s "${list}" "${ROOT}/THIRD-PARTY-LICENSES.md"
}

@test "Scorpio's application without jars stops the bake, named" {
    mkdir -p "${W}/scorpio/AllInOneRunner/target/quarkus-app"
    echo "BSD 3-Clause, NEC" > "${W}/scorpio/LICENSE"
    git -C "${W}/scorpio" init -q
    git -C "${W}/scorpio" add LICENSE
    git -C "${W}/scorpio" -c user.name=t -c user.email=t@example.org -c commit.gpgsign=false commit -qm t
    run ! bake --scorpio "${W}/scorpio"
    [[ "${output}" == *"no jars under ${W}/scorpio/AllInOneRunner/target/quarkus-app: build the application first"* ]]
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
    grep -qx "crane copy localhost:12345/ibn40/kafka-bridge:${ENV_TAG} docker.io/ibn40/kafka-bridge:nightly-2026-12-19" "${CALLS}"
    grep -qx "crane copy localhost:12345/ibn40/scorpio-all-in-one-runner:${ENV_TAG} docker.io/ibn40/scorpio-all-in-one-runner:latest" "${CALLS}"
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
    grep -qx "crane copy --insecure localhost:12345/ibn40/kafka-bridge:${ENV_TAG} localhost:5001/ibn40/kafka-bridge:trial" "${CALLS}"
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
    grep -qx "skopeo copy -q --all --src-tls-verify=false docker://localhost:12345/ibn40/scorpio-all-in-one-runner:${ENV_TAG} oci:.*" <(sed 's#oci:[^ ]*#oci:.*#' "${CALLS}") || grep -q "docker://localhost:12345/ibn40/scorpio-all-in-one-runner:${ENV_TAG}" "${CALLS}"
    : > "${CALLS}"
    run -0 bash "${ROOT}/test/platform-images.sh" load "${W}/images.tar.zst"
    [[ "${output}" == *"pushed 3 images to localhost:12345"* ]]
    grep -q -- "--all --dest-tls-verify=false oci:.*:ibn40/kafka-bridge:${ENV_TAG} docker://localhost:12345/ibn40/kafka-bridge:${ENV_TAG}" "${CALLS}"
}

# publishing_stubs: crane with the images' version, syft, and python3 for the two source scripts
publishing_stubs() {
    crane_stub
    mv "${W}/bin/crane" "${W}/bin/crane-copy"
    cat > "${W}/bin/crane" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = config ]; then echo "crane $*" >> "${CALLS}"; echo '{"config": {"Labels": {"org.opencontainers.image.version": "'"${BUILT_AS:-nightly-2026-12-22}"'"}}}'; exit 0; fi
exec crane-copy "$@"
STUB
    cat > "${W}/bin/syft" <<'STUB'
#!/usr/bin/env bash
echo "syft http=${SYFT_REGISTRY_INSECURE_USE_HTTP:-} $*" >> "${CALLS}"
for arg in "$@"; do case "${arg}" in spdx-json=*) echo '{"packages": [{}, {}]}' > "${arg#spdx-json=}" ;; esac; done
STUB
    cat > "${W}/bin/python3" <<'STUB'
#!/usr/bin/env bash
echo "python3 ${1##*/} ${*:2}" >> "${CALLS}"
case "$1" in *"${FAIL:-none}") echo "error: deb foo 1: no source" >&2; exit 1 ;; esac
STUB
    chmod +x "${W}/bin/"*
}
publish() { bash "${ROOT}/.github/scripts/publish-with-sources.sh" "${W}/work" "$@"; }

@test "the source image is pushed before the images, from the SBOMs of the tested ones" {
    publishing_stubs
    DOCKER_USERNAME=user DOCKER_PASSWORD=secret run -0 --separate-stderr publish nightly-2026-12-22 latest
    [ "${output}" = "kafka-bridge:nightly-2026-12-22 fuseki:nightly-2026-12-22 scorpio-all-in-one-runner:nightly-2026-12-22" ]
    [ "$(grep -c "^syft http=true scan registry:localhost:12345/ibn40/.*:${ENV_TAG} " "${CALLS}")" -eq 3 ]
    [ "$(grep -oE '^(syft|python3 [a-z-]+\.py|crane copy)' "${CALLS}" | uniq | tr '\n' ';')" = "syft;python3 image-sources.py;python3 source-image.py;crane copy;" ]
    grep "^python3 image-sources.py" "${CALLS}" | grep -q -- "--release"
    [ "$(grep "^python3 image-sources.py" "${CALLS}" | grep -o -- "--sbom [a-z-]*=" | wc -l)" -eq 3 ]
    grep -q -- "--to docker.io/ibn40/digitaltwin-sources:nightly-2026-12-22 --earlier newest-nightly" "${CALLS}"
    [ "$(grep -c '^crane copy .*:latest$' "${CALLS}")" -eq 3 ]
    run ! grep -q secret "${CALLS}"
}

@test "a source that can't be found, or a source image that fails, keeps the images back" {
    publishing_stubs
    FAIL=image-sources.py run ! publish nightly-2026-12-22 latest
    run ! grep -qE "source-image.py|crane copy" "${CALLS}"
    : > "${CALLS}"
    FAIL=source-image.py run ! publish nightly-2026-12-22 latest
    run ! grep -q "crane copy" "${CALLS}"
}

@test "an image built for another tag is not published" {
    publishing_stubs
    BUILT_AS=nightly-2026-12-21 run ! publish nightly-2026-12-22 latest
    [[ "${output}" == *"was built as nightly-2026-12-21, not as nightly-2026-12-22"* ]]
    run ! grep -qE "crane copy|source-image.py" "${CALLS}"
}

@test "a list before gives the licenses, when there is one" {
    publishing_stubs
    mkdir -p "${W}/work"; echo '{}' > "${W}/work/before.json"
    run -0 publish nightly-2026-12-22
    grep -q -- "--licenses-from ${W}/work/before.json" "${CALLS}"
}

@test "what it prints names no registry and no account: a job output with a secret's value is dropped" {
    # In a release DOCKER_PREFIX is a secret; GitHub dropped the images output,
    # and the release's files job got none (#1642).
    publishing_stubs
    BUILT_AS=v1.0.0-rc1 DOCKER_PREFIX=s3cr3t-account run -0 --separate-stderr publish v1.0.0-rc1
    grep -q "crane copy .* docker.io/s3cr3t-account/kafka-bridge:v1.0.0-rc1" "${CALLS}"
    [ "${output}" = "kafka-bridge:v1.0.0-rc1 fuseki:v1.0.0-rc1 scorpio-all-in-one-runner:v1.0.0-rc1" ]
    [[ "${output}" != *s3cr3t* && "${output}" != *docker.io* ]]
}
