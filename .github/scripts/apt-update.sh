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
# `apt-get update` for CI and the platform scripts: the one place that runs it
# (test/bats-unit/nightly-guards.bats). It leaves out the package servers the
# runner images list and nothing here installs from: packages.microsoft.com
# answered 403, and that alone ended jobs with exit code 100 before any test
# ran (#1467). The machine's own source files stay as they are: apt reads
# filtered copies, for this call only. Every other server still has to answer.
#
#   apt-update.sh [apt-get options]     e.g. apt-update.sh -qq
#
# APT_SOURCES_DIR: where sources.list and sources.list.d are (default /etc/apt).
set -e

UNUSED_HOSTS='packages\.microsoft\.com'
sources=${APT_SOURCES_DIR:-/etc/apt}
sudo=$([ "$(id -u)" -eq 0 ] || echo sudo)

filtered=$(mktemp -d)
trap 'rm -rf "${filtered}"' EXIT
chmod 755 "${filtered}"     # apt fetches as the user _apt
mkdir "${filtered}/sources.list.d"
touch "${filtered}/sources.list"

# One entry per line in *.list, per paragraph in *.sources.
for file in "${sources}"/sources.list "${sources}"/sources.list.d/*.list; do
    [ -f "${file}" ] || continue
    awk -v unused="${UNUSED_HOSTS}" '$0 !~ unused' "${file}" > "${filtered}${file#"${sources}"}"
done
for file in "${sources}"/sources.list.d/*.sources; do
    [ -f "${file}" ] || continue
    awk -v unused="${UNUSED_HOSTS}" 'BEGIN { RS = ""; ORS = "\n\n" } $0 !~ unused' "${file}" \
        > "${filtered}${file#"${sources}"}"
done

# List-Cleanup off: the lists of a server left out stay as they were.
# Retries: the mirrors answer GitHub's runners with 503 at times.
${sudo} apt-get -o "Dir::Etc::sourcelist=${filtered}/sources.list" \
    -o "Dir::Etc::sourceparts=${filtered}/sources.list.d" \
    -o APT::Get::List-Cleanup=0 -o Acquire::Retries=5 "$@" update
