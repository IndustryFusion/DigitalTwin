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
# install-syft.sh <directory>: puts syft, pinned by its checksum, into
# <directory>. It writes the SBOMs of the images (#1421, #1527).
set -euo pipefail

VERSION=1.58.0
SHA256=8bf6b1b9f1cd0b9eaca595f8f4b45f5d2815850a5b0f78d31fac0023772d24e8
dir="${1:?usage: $0 <directory>}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "${dir}"
archive="$(mktemp)"
sh "${root}/DebeziumPostgresConnector/fetch-verified.sh" \
    "https://github.com/anchore/syft/releases/download/v${VERSION}/syft_${VERSION}_linux_amd64.tar.gz" \
    "${SHA256}" "${archive}"
tar -xzf "${archive}" -C "${dir}" syft
rm -f "${archive}"
"${dir}/syft" version
