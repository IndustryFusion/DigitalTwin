#!/usr/bin/env bash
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
# Gives local images /licenses and the labels (images/Dockerfile) and keeps
# their names (#1527):
#
# finish-image.sh --compose
#   every image of docker-compose.yml, under DOCKER_PREFIX and DOCKER_TAG
# finish-image.sh <image> <Dockerfile> <checkout> <address> <license>
#   an image of another project: its LICENSE, commit, address and license
#
# The base image is the one the Dockerfile's last stage starts from. Its digest
# is written only when the base's layers are the first ones of the image: a tag
# such as node:24 can have moved since. Then the label stays empty, and a
# warning says so.
#
# IMAGE_VERSION replaces the version git says. Needs docker with buildx, and jq.
set -euo pipefail

usage="usage: $0 --compose | <image> <Dockerfile> <checkout> <address> <license>"
root="$(cd "$(dirname "$0")/.." && pwd)"

# The image of the last FROM: names of stages followed, ARG defaults put in
base_of() {
    python3 - "$1" <<'PY'
import re, sys
args, stages, last = {}, {}, None
text = re.sub(r'\\\n', ' ', open(sys.argv[1], encoding='utf-8').read())
for line in text.splitlines():
    arg = re.match(r'\s*ARG\s+(\w+)=(\S+)', line, re.I)
    if arg and last is None:            # only those before the first FROM count
        args[arg[1]] = arg[2].strip('"\'')
    start = re.match(r'\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?', line, re.I)
    if start:
        name = re.sub(r'\$\{?(\w+)\}?', lambda m: args.get(m[1], m[0]), start[1])
        last = stages.get(name.lower(), name)
        if start[2]:
            stages[start[2].lower()] = last
if not last or '$' in last:
    sys.exit(f'no base image found in {sys.argv[1]}: {last}')
print(last)
PY
}

# starts_with <layers> <layers of a base>: both JSON arrays
starts_with() { jq -en --argjson a "$1" --argjson b "$2" '($b | length) > 0 and $a[0:($b | length)] == $b' > /dev/null; }

# digest_of <image> <base>: the digest of the base whose layers the image has: the local copy's, else the registry's
digest_of() {
    local image="$1" base="$2" own layers digest
    own="$(docker image inspect "${image}" --format '{{json .RootFS.Layers}}')"
    if layers="$(docker image inspect "${base}" --format '{{json .RootFS.Layers}}' 2> /dev/null)" && starts_with "${own}" "${layers}"; then
        digest="$(docker image inspect "${base}" --format '{{join .RepoDigests "\n"}}' | awk -F@ -v name="${base%:*}" '$1 == name { print $2; exit }')"
        [ -z "${digest}" ] || { echo "${digest}"; return; }
    fi
    digest="$(docker buildx imagetools inspect "${base}" --format '{{json .Manifest}}' 2> /dev/null | jq -er .digest)" || return 0
    layers="$(docker buildx imagetools inspect "${base%:*}@${digest}" --format '{{json .Image}}' \
        | jq -c '(if has("rootfs") then . else ."linux/amd64" end).rootfs.diff_ids // []')" || return 0
    if starts_with "${own}" "${layers}"; then echo "${digest}"; fi
}

# finish <image> <Dockerfile> <checkout> <address> <license>
finish() {
    local image="$1" dockerfile="$2" checkout="$3" address="$4" license="$5" base digest revision version context
    base="$(base_of "${dockerfile}")"
    digest="$(digest_of "${image}" "${base}")"
    [ -n "${digest}" ] || echo "warning: ${image}: ${base} is not what the image was built on any more, or can't be read; no digest in the label" >&2
    revision="$(git -C "${checkout}" rev-parse HEAD)"
    # this repository's tag, or the version in .env with the commit
    version="${IMAGE_VERSION:-$(git -C "${root}" describe --tags --exact-match 2> /dev/null \
        || echo "$(sed -n 's/^DOCKER_TAG=//p' "${root}/.env")-$(git -C "${root}" rev-parse --short=9 HEAD)")}"

    context="${work}/context"
    mkdir -p "${work}/context/licenses"
    find "${context}/licenses" -type f -delete
    if [ "${checkout}" = "${root}" ]; then
        cp "${root}/LICENSE" "${root}/NOTICE" "${root}/THIRD-PARTY-LICENSES.md" "${root}/images/README.md" "${context}/licenses/"
    else
        cp "${checkout}/LICENSE" "${context}/licenses/"
        cp "${root}/images/README-other-project.md" "${context}/licenses/README.md"
    fi
    chmod -R a+rX "${context}"
    docker build -q -t "${image}" -f "${root}/images/Dockerfile" \
        --build-arg IMAGE="${image}" --build-arg LICENSES="${license}" --build-arg SOURCE="${address}" \
        --build-arg REVISION="${revision}" --build-arg VERSION="${version}" \
        --build-arg BASE_NAME="${base}" --build-arg BASE_DIGEST="${digest}" "${context}" > /dev/null
    echo "${image}: ${version}, on ${base}@${digest:-unknown}"
}

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
if [ "${1:-}" = --compose ]; then
    (cd "${root}" && docker-compose config --format json) \
        | jq -er '.services[] | [.image, .build.context + "/" + .build.dockerfile] | @tsv' > "${work}/images"
    [ -s "${work}/images" ] || { echo "error: docker-compose.yml names no image" >&2; exit 1; }
    while IFS=$'\t' read -r image dockerfile; do
        finish "${image}" "${dockerfile}" "${root}" https://github.com/IndustryFusion/DigitalTwin Apache-2.0 < /dev/null
    done < "${work}/images"
else
    [ "$#" -eq 5 ] || { echo "${usage}" >&2; exit 2; }
    finish "$@"
fi
