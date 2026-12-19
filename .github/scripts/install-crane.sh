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
# install-crane.sh <directory>: puts crane, pinned by its checksum, into
# <directory> (#1527).
set -euo pipefail

VERSION=0.22.1
SHA256=0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0
dir="${1:?usage: $0 <directory>}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "${dir}"
archive="$(mktemp)"
sh "${root}/DebeziumPostgresConnector/fetch-verified.sh" \
    "https://github.com/google/go-containerregistry/releases/download/v${VERSION}/go-containerregistry_Linux_x86_64.tar.gz" \
    "${SHA256}" "${archive}"
tar -xzf "${archive}" -C "${dir}" crane
rm -f "${archive}"
"${dir}/crane" version
