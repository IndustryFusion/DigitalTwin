#!/bin/bash
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# The assembled form of a KMS package with components (contracts/kms-package),
# for the Makefile: prints the directory to build from.
#
#   assemble_kms.sh <package> [semforge command, e.g. "python -m semforge"]
#
# Assembled with the SemForge SDK into merged-kms/assembled-<name>-<path hash>,
# again only when the package's files changed (one added, changed or
# deleted). The
# entities carry the context inline unless the package declares
# `assemble: {context: published}`. Everything the SDK says goes to stderr;
# stdout is the directory, or nothing when it failed.

set -u
package=$1
semforge=${2:-semforge}
here=$(cd "$(dirname "$0")" && pwd)
absolute=$(cd "$package" && pwd) || exit 1
# One directory per package path: the package's name, readable, and a hash of
# its whole path, so /a/b_c and /a_b/c never share one, and no space or other
# character make cannot take reaches the Makefile (#947).
name=$(basename "$absolute")
hash=$(printf '%s' "$absolute" | sha256sum | cut -c1-16)
target="$here/merged-kms/assembled-${name//[^A-Za-z0-9._-]/_}-$hash"
stamp="$target/.assembled"

# What the assembly was made from: every file of the package with its size and
# time, so a changed, added or deleted file assembles it again.
fingerprint=$(cd "$absolute" && find . \( -path ./.semforge -o -path ./.git \) -prune -o \
    -type f -printf '%P %s %T@\n' | LC_ALL=C sort | sha256sum | cut -d' ' -f1)
if [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$fingerprint" ]; then
    echo "$target"
    exit 0
fi
rm -rf "$target"
mkdir -p "$(dirname "$target")"
if ! $semforge assemble "$absolute" -o "$target" --default-context inline >&2; then
    rm -rf "$target"
    exit 1
fi
echo "$fingerprint" > "$stamp"
echo "$target"
