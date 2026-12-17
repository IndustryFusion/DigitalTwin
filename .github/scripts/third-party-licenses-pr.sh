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
# third-party-licenses-pr.sh <generated file> <its changes, markdown>: opens a
# pull request that replaces THIRD-PARTY-LICENSES.md, or updates the open one.
# It never merges. It writes one fixed branch, and only after it has checked
# that the commit changes that one file.
#
# The commit is made through GitHub's API, so that GitHub signs it. Needs gh,
# jq, GH_TOKEN, GITHUB_REPOSITORY and GITHUB_REF_NAME (the branch to merge to).
set -euo pipefail

new="${1:?usage: $0 <generated file> <changes>}"
changes="${2:?usage: $0 <generated file> <changes>}"
file=THIRD-PARTY-LICENSES.md
branch=automation/third-party-licenses
base="${GITHUB_REF_NAME:?}"
api="repos/${GITHUB_REPOSITORY:?}"
here="$(dirname "$0")"
tmp="$(mktemp -d)"

if [ "${base}" = "${branch}" ]; then
    echo "error: ${branch} can't be proposed for itself" >&2
    exit 1
fi

open="$(gh api "${api}/pulls?state=open&base=${base}&head=${GITHUB_REPOSITORY%%/*}:${branch}" --jq '.[0].number // empty')"
if [ -n "${open}" ]; then
    # As base64: gh rewrites escape sequences such as \u001b in what it prints.
    blob="$(gh api "${api}/contents/${file}?ref=${branch}" --jq .sha)"
    gh api "${api}/git/blobs/${blob}" --jq .content | base64 -d > "${tmp}/proposed"
    status=0
    python3 "${here}/third_party_licenses.py" compare "${tmp}/proposed" "${new}" > /dev/null || status=$?
    case "${status}" in
        0) echo "pull request #${open} already proposes this"; exit 0 ;;
        1) ;;
        *) exit "${status}" ;;
    esac
fi

{
    echo "The third-party licenses changed. The license scan generated this file from FOSSA's report; a person decides and merges."
    echo
    # GitHub takes descriptions of up to 65536 characters
    head -c 50000 "${changes}"
    echo
    echo
    echo "Before merging, look at the new and the changed licenses. GitHub starts no checks for a pull request opened by a workflow: close and reopen it to start them."
} > "${tmp}/body.md"

parent="$(gh api "${api}/git/ref/heads/${base}" --jq .object.sha)"
base64 -w0 "${new}" > "${tmp}/content"
jq -n --rawfile content "${tmp}/content" '{encoding: "base64", content: $content}' > "${tmp}/blob.json"
blob="$(gh api "${api}/git/blobs" --input "${tmp}/blob.json" --jq .sha)"
jq -n --arg base "${parent}" --arg path "${file}" --arg sha "${blob}" \
    '{base_tree: $base, tree: [{path: $path, mode: "100644", type: "blob", sha: $sha}]}' > "${tmp}/tree.json"
tree="$(gh api "${api}/git/trees" --input "${tmp}/tree.json" --jq .sha)"
jq -n --arg message "chore(licenses): update ${file}" --arg tree "${tree}" --arg parent "${parent}" \
    '{message: $message, tree: $tree, parents: [$parent]}' > "${tmp}/commit.json"
commit="$(gh api "${api}/git/commits" --input "${tmp}/commit.json" --jq .sha)"

touched="$(gh api "${api}/commits/${commit}" --jq '.files[].filename')"
if [ "${touched}" != "${file}" ]; then
    echo "error: the commit changes other files than ${file}, nothing pushed: ${touched}" >&2
    exit 1
fi

if gh api "${api}/git/ref/heads/${branch}" > /dev/null 2>&1; then
    gh api -X PATCH "${api}/git/refs/heads/${branch}" -f sha="${commit}" -F force=true > /dev/null
else
    gh api "${api}/git/refs" -f ref="refs/heads/${branch}" -f sha="${commit}" > /dev/null
fi

if [ -n "${open}" ]; then
    gh api -X PATCH "${api}/pulls/${open}" -F body=@"${tmp}/body.md" > /dev/null
    echo "updated pull request #${open}"
else
    gh api "${api}/pulls" -f title="chore(licenses): update ${file}" -f head="${branch}" -f base="${base}" \
        -F body=@"${tmp}/body.md" --jq '"opened pull request #\(.number)"'
fi
