#!/bin/bash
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
# Builds the project manual (#1565) into site/: XANA's repository is checked out into xana/ first, then MkDocs builds
# strictly, so a page in no chapter or a link to a missing page fails the build.
#
#   docs/build.sh                 build into site/, with XANA's main (XANA_REF: another branch or tag)
#   docs/build.sh serve           serve with live reload on http://127.0.0.1:8000
#   docs/build.sh release <tag>   build the manual of a release (#1628): with the newest XANA release (the highest v*
#                                 tag that is no release candidate) whose docs/digitaltwin-release names a DigitalTwin
#                                 release not newer than <tag> (a release candidate of <tag> compares as its release),
#                                 or XANA's main, with a banner on every XANA page, while there is none. A XANA tag
#                                 named in docs/xana-release pins it instead; a pin that doesn't exist or needs a newer
#                                 DigitalTwin fails before anything is built
#   docs/build.sh publish <tag>   the release build, then the version <tag> on gh-pages with mike: a release becomes
#                                 `latest` and the default, a release candidate gets no alias
#
# Every build records the XANA reference it used in site/xana.json and the footer (docs/hooks/xana_pairing.py).
# XANA_DIR: a local XANA checkout instead of a clone. XANA_URL: XANA's repository (tests).

set -euo pipefail
cd "$(dirname "$0")/.."
XANA_URL=${XANA_URL:-https://github.com/IndustryFusion/XANA-AI-PDT.git}
mode=${1:-}
if [ "$mode" = release ] || [ "$mode" = publish ]; then
    tag=${2:?"docs/build.sh $mode <tag>"}
    pin=$(tr -d '[:space:]' < docs/xana-release 2>/dev/null || true)
    if ! choice=$(python3 docs/hooks/xana_pairing.py choose "$XANA_URL" "$tag" "$pin"); then
        echo "The manual of $tag can't be built." >&2
        exit 1
    fi
    read -r XANA_REF XANA_NEEDS <<< "$choice"
    echo "The manual of $tag is built with XANA $XANA_REF${XANA_NEEDS:+ (for DigitalTwin $XANA_NEEDS and later)}." >&2
    export XANA_REF XANA_NEEDS MANUAL_REF=$tag
    rm -rf xana
fi
XANA_REF=${XANA_REF:-main}
export XANA_REF
if [ -n "${XANA_DIR:-}" ]; then
    rm -rf xana && ln -s "$(cd "$XANA_DIR" && pwd)" xana
elif [ ! -e xana ]; then
    git clone --quiet --depth 1 --branch "$XANA_REF" "$XANA_URL" xana
fi
if [ "$mode" = serve ]; then
    exec mkdocs serve
fi
mkdocs build --strict
if [ "$mode" = publish ]; then
    # mike builds the site once more itself, with the same references; a failed build above published nothing
    read -r -a aliases <<< "$(python3 docs/hooks/xana_pairing.py aliases "$tag")"
    if [ "${#aliases[@]}" -gt 0 ]; then
        mike deploy --push --update-aliases "$tag" "${aliases[@]}"
    else
        mike deploy --push "$tag"
    fi
    # the root follows `latest` once a release exists, before that the newest release candidate (#1652)
    default=$(python3 docs/hooks/xana_pairing.py default "$tag" --pages gh-pages)
    if [ -n "$default" ]; then
        mike set-default --push "$default"
    fi
fi
