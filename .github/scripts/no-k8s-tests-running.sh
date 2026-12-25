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
# no-k8s-tests-running.sh: fails while a run of the K8s tests or of the nightly
# is in progress, from main or from a pull request (label e2e-full). The Docker
# cleanup started by hand runs it first: on the runner of the K8s tests it
# deletes every k3d cluster, and in nightly 51584560057 it deleted the cluster
# between two jobs of the K8s tests (#1641).
#
# The repository is public, so the list of runs is read without a token.
# GITHUB_REPOSITORY names the repository; GITHUB_API_URL the API (tests).
set -euo pipefail

repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set}"
api="${GITHUB_API_URL:-https://api.github.com}"
watched='.github/workflows/k8s-tests.yaml .github/workflows/nightly.yaml'

running="$(curl -sSf -m 30 "${api}/repos/${repo}/actions/runs?status=in_progress&per_page=100")" || {
    echo "::error::the list of running workflows can't be read; nothing is cleaned up" >&2
    exit 1
}
busy="$(jq -r --arg watched "${watched}" '
    ($watched | split(" ")) as $paths
    | .workflow_runs[]? | select(.path as $p | $paths | index($p))
    | "\(.name) \(.id) (\(.event), \(.head_branch))"' <<<"${running}")"
if [ -n "${busy}" ]; then
    echo "::error::the K8s tests use the cluster now; start the cleanup when they have ended:" >&2
    echo "${busy}" >&2
    exit 1
fi
echo "no run of the K8s tests or of the nightly is in progress"
