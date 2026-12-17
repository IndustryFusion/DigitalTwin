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
# check-images.sh <local image>...: fails and names what an image lacks of the
# license files and labels every published image has (#1527).
set -euo pipefail

[ "$#" -gt 0 ] || { echo "usage: $0 <image>..." >&2; exit 2; }
missing=0
lacks() {
    echo "::error::$1 has no $2"
    missing=1
}
for image in "$@"; do
    config="$(docker image inspect "${image}" --format '{{json .Config}}')"
    for label in licenses source revision version base.name base.digest; do
        jq -e --arg l "org.opencontainers.image.${label}" '(.Labels[$l] // "") != ""' <<< "${config}" > /dev/null \
            || lacks "${image}" "label org.opencontainers.image.${label}"
    done
    files=(LICENSE README.md)
    # an image of this repository has its notices, too
    if jq -e '.Labels["org.opencontainers.image.source"] == "https://github.com/IndustryFusion/DigitalTwin"' <<< "${config}" > /dev/null; then
        files+=(NOTICE THIRD-PARTY-LICENSES.md)
    fi
    # copied out, so that it works for an image without a shell
    container="$(docker create "${image}" true)"
    found="$(docker cp "${container}:/licenses" - 2> /dev/null | tar -t 2> /dev/null)" || found=''
    docker rm "${container}" > /dev/null
    for file in "${files[@]}"; do
        grep -qxF "licenses/${file}" <<< "${found}" || lacks "${image}" "/licenses/${file}"
    done
done
[ "${missing}" = 0 ] || exit 1
echo "$# images have the license files and the labels"
