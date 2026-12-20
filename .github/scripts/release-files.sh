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
# release-files.sh <tag> <directory of SBOMs> "<image> ...": adds the SBOMs of
# the repository and of every image, THIRD-PARTY-LICENSES.md and NOTICE to the
# GitHub release of <tag>. It adds files and does nothing else: the release
# must exist, and an SBOM must be there for each image. A file the release
# already has stays as it is. Needs gh, GH_TOKEN and GITHUB_REPOSITORY.
set -euo pipefail

usage="usage: $0 <tag> <directory of SBOMs> \"<image> ...\""
tag="${1:?${usage}}"
sboms="${2:?${usage}}"
read -r -a images <<< "${3:?${usage}}"
root="$(dirname "$0")/../.."

files=("${sboms}/${GITHUB_REPOSITORY#*/}.spdx.json")
for image in "${images[@]}"; do
    name="${image##*/}"
    files+=("${sboms}/${name%%:*}.spdx.json")
done
files+=("${sboms}/image-sources.json" "${root}/THIRD-PARTY-LICENSES.md" "${root}/NOTICE")

missing=0
for file in "${files[@]}"; do
    if [ ! -s "${file}" ]; then
        echo "::error::${file##*/} is missing or empty, nothing added" >&2
        missing=1
    fi
done
[ "${missing}" = 0 ] || exit 1

if ! gh release view "${tag}" --repo "${GITHUB_REPOSITORY}" --json tagName > /dev/null; then
    echo "::error::${tag} has no release yet. Create it on GitHub, then run this job again." >&2
    exit 1
fi

# Uploads what the release doesn't have yet, so a lost connection or a second
# run takes no file away.
for attempt in 1 2 3 4; do
    present="$(gh release view "${tag}" --repo "${GITHUB_REPOSITORY}" --json assets --jq '.assets[].name')" || present=unknown
    todo=()
    for file in "${files[@]}"; do
        grep -qxF "${file##*/}" <<< "${present}" || todo+=("${file}")
    done
    if [ "${#todo[@]}" = 0 ]; then
        echo "${tag} has all ${#files[@]} files"
        exit 0
    fi
    [ "${attempt}" -lt 4 ] || break
    [ "${attempt}" = 1 ] || sleep "${RETRY_DELAY:-20}"
    if [ "${present}" != unknown ]; then
        echo "adding to ${tag}: ${todo[*]##*/}"
        gh release upload "${tag}" --repo "${GITHUB_REPOSITORY}" "${todo[@]}" || true
    fi
done
echo "::error::${tag} lacks ${todo[*]##*/}" >&2
exit 1
