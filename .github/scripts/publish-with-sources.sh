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
# publish-with-sources.sh <work directory> <tag> [<further tag>...]: publishes
# the platform's images from the cluster's registry together with their source
# code (#1527, point 4), in this order:
#   1. an SBOM of every image, <work directory>/sboms/<image>.spdx.json;
#   2. the list of what needs its source, <work directory>/list/image-sources.json;
#   3. the source image digitaltwin-sources:<tag>;
#   4. the images, under <tag> and the further tags.
# A source that can't be found, or an image that wasn't built for <tag>, ends
# it before any image is published. Prints the published images of <tag> as
# <image>:<tag>, without registry and account: a release takes the account
# (DOCKER_PREFIX) from a secret, and GitHub drops a job output that contains a
# secret's value (#1642).
#
# <work directory>/before.json, when it is there, is a list before, whose
# licenses are taken; <work directory>/state.json keeps the source groups that
# are pushed, for a run after a failed one. Needs crane, syft and python3 on
# the PATH, docker login for the images, and DOCKER_USERNAME and
# DOCKER_PASSWORD for the source image. DOCKER_PREFIX and PUBLISH_REGISTRY as
# in publish-images.sh.
set -euo pipefail

usage="usage: $0 <work directory> <tag> [<further tag>...]"
work="${1:?${usage}}"
tag="${2:?${usage}}"
shift 2
scripts="$(cd "$(dirname "$0")" && pwd)"
target="${PUBLISH_REGISTRY:-docker.io}"
plain=()
case "${target}" in localhost:*|127.0.0.1:*) plain=(--plain-http) ;; esac

mkdir -p "${work}/sboms" "${work}/list"
images="$(bash "${scripts}/publish-images.sh" --list)"
sboms=()
while read -r image; do
    name="${image##*/}"
    name="${name%%:*}"
    # The README in /licenses names the source image of the tag the image was built for
    version="$(crane config "${image}" | jq -r '.config.Labels["org.opencontainers.image.version"]')"
    [ "${version}" = "${tag}" ] || { echo "error: ${name} was built as ${version}, not as ${tag}; nothing is published" >&2; exit 1; }
    # the cluster's registry on this machine, over plain HTTP
    SYFT_REGISTRY_INSECURE_USE_HTTP=true syft scan "registry:${image}" -q -o "spdx-json=${work}/sboms/${name}.spdx.json"
    echo "${name}: $(jq -e '.packages | length | select(. > 1)' "${work}/sboms/${name}.spdx.json") packages" >&2
    sboms+=(--sbom "${name}=${work}/sboms/${name}.spdx.json")
done <<< "${images}"

before=()
[ ! -s "${work}/before.json" ] || before=(--licenses-from "${work}/before.json")
python3 "${scripts}/image-sources.py" list "${sboms[@]}" ${before[@]+"${before[@]}"} --release \
    --out "${work}/list/image-sources.json"
REGISTRY_USERNAME="${DOCKER_USERNAME:-}" REGISTRY_PASSWORD="${DOCKER_PASSWORD:-}" \
    python3 "${scripts}/source-image.py" ${plain[@]+"${plain[@]}"} --list "${work}/list/image-sources.json" \
    --to "${target}/${DOCKER_PREFIX:-ibn40}/digitaltwin-sources:${tag}" --earlier newest-nightly --state "${work}/state.json"
published="$(bash "${scripts}/publish-images.sh" "${tag}" "$@")"
# each image once, under <tag>, by its name only
tr ' ' '\n' <<< "${published}" | grep -F ":${tag}" | sed 's#.*/##' | tr '\n' ' ' | sed 's/ $//'
echo
