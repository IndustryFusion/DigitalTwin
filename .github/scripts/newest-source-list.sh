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
# newest-source-list.sh <file>: puts the source list of the newest nightly
# (artifact sbom-image-sources of main) into <file>, so that a release reads
# the licenses from there and doesn't depend on deps.dev (#1527). Without one
# it warns and writes nothing. Needs gh, GH_TOKEN, GITHUB_REPOSITORY, unzip.
set -euo pipefail

file="${1:?usage: $0 <file>}"
id="$(gh api "repos/${GITHUB_REPOSITORY}/actions/artifacts?name=sbom-image-sources&per_page=20" \
    --jq '[.artifacts[] | select(.expired | not) | select(.workflow_run.head_branch == "main")][0].id // empty')"
if [ -z "${id}" ]; then
    echo "::warning::No list of a nightly; deps.dev is asked for every package"
    exit 0
fi
archive="$(mktemp)"
gh api "repos/${GITHUB_REPOSITORY}/actions/artifacts/${id}/zip" > "${archive}"
unzip -p "${archive}" image-sources.json > "${file}"
rm -f "${archive}"
echo "licenses from artifact ${id}"
