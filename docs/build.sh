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
#   docs/build.sh release <tag>   build the manual of a release: with the XANA release named in docs/xana-release,
#                                 failing, before anything is built, when it is missing or doesn't exist
#
# XANA_DIR: a local XANA checkout instead of a clone. XANA_URL: XANA's repository (tests).

set -euo pipefail
cd "$(dirname "$0")/.."
XANA_URL=${XANA_URL:-https://github.com/IndustryFusion/XANA-AI-PDT.git}
if [ "${1:-}" = release ]; then
    tag=${2:?"docs/build.sh release <tag>"}
    paired=$(tr -d '[:space:]' < docs/xana-release 2>/dev/null || true)
    if [ -z "$paired" ]; then
        echo "The manual of $tag can't be built: docs/xana-release names no XANA release." >&2
        exit 1
    fi
    if ! git ls-remote --exit-code --tags "$XANA_URL" "refs/tags/$paired" >/dev/null; then
        echo "The manual of $tag can't be built: XANA has no release $paired (docs/xana-release)." >&2
        exit 1
    fi
    export XANA_REF=$paired MANUAL_REF=$tag
    rm -rf xana
fi
XANA_REF=${XANA_REF:-main}
export XANA_REF
if [ -n "${XANA_DIR:-}" ]; then
    rm -rf xana && ln -s "$(cd "$XANA_DIR" && pwd)" xana
elif [ ! -e xana ]; then
    git clone --quiet --depth 1 --branch "$XANA_REF" "$XANA_URL" xana
fi
if [ "${1:-}" = serve ]; then
    exec mkdocs serve
fi
mkdocs build --strict
