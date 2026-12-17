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
# license-headers.sh [<directory>]: fails and names every source file tracked
# by git (Python, JavaScript, Java, shell) that has no license header in its
# first 4000 characters. An empty file needs none. The header may be the
# Apache-2.0 one or the BSD one of the files NgsildAgent took over; who holds
# the copyright is not checked.
set -euo pipefail

cd "${1:-$(dirname "$0")/../..}"
missing=0
while IFS= read -r -d '' file; do
    if [ -L "${file}" ] || ! grep -q '[^[:space:]]' "${file}"; then continue; fi
    if ! head -c 4000 "${file}" | grep -qE 'Licensed under the Apache License, Version 2\.0|Redistribution and use in source and binary forms'; then
        echo "no license header: ${file}"
        missing=$((missing + 1))
    fi
done < <(git ls-files -z -- '*.py' '*.js' '*.mjs' '*.cjs' '*.ts' '*.java' '*.sh' '*.bash' '*.bats')
if [ "${missing}" -gt 0 ]; then
    echo "${missing} files without a license header; CONTRIBUTING.md, Conventions, says which" >&2
    exit 1
fi
echo "every source file has a license header"
