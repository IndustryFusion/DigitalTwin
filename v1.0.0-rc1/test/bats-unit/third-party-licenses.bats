#!/usr/bin/env bats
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
# The generator of THIRD-PARTY-LICENSES.md (#1421): what it keeps, what it
# refuses, and when two files say the same.

# shellcheck disable=SC2016,SC2030,SC2031  # literal text; bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
TOOL="${ROOT}/.github/scripts/third_party_licenses.py"
FILE="${ROOT}/THIRD-PARTY-LICENSES.md"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    report 12/17/26 1111111 "pkg-a (1.0)|MIT" "@org/pkg-b (2.0)|ISC" > report.md
    printf 'old\n<!-- MANUAL BEGIN: maintained by hand, kept by the generator -->\nby hand: & \\1 $x\n<!-- MANUAL END -->\nold\n' > current.md
}

# report <date> <revision> "<name (version)>|<licenses>"...: a report as FOSSA writes it
report() {
    local row
    printf -- '---\n\n# 3rd-Party Software for [https://example.org/raw.git]()\n\nDate generated | Revision ID\n:---: | :---:\n%s | %s\n\n---\n\n' "$1" "$2"
    printf '## Declared License\nNo declared license found\n\n## First Party Licenses\n**No licenses found.**\n\n## Dependencies\n\nPackage|Licenses|Concluded Licenses\n---|---|---\n'
    shift 2
    for row in "$@"; do printf '**[%s](#anchor)**|%s|-\n' "${row%|*}" "${row#*|}"; done
    for row in "$@"; do
        printf '\n### [%s](https://example.org/)\n#### Declared Licenses\n%s\n```\nCopyright (c) Somebody\n```\n' "${row%|*}" "${row#*|}"
        printf '**Authors**: Jane Doe, jane@example.org\n**Authors**: joe@example.org\n'
    done
}

build() {
    python3 "${TOOL}" build --report "${1}" --current "${2:-current.md}" --name "Some Project" \
        --url https://example.org/project --output "${3:-new.md}"
}

@test "the file names the project, the report's date and revision, and every component" {
    build report.md
    [ "$(head -1 new.md)" = "# Third-party licenses of Some Project" ]
    grep -qF '[Some Project](https://example.org/project)' new.md
    grep -qF 'FOSSA report of 2026-12-17, revision 1111111.' new.md
    grep -qF '### [pkg-a (1.0)]' new.md
    grep -qF '### [@org/pkg-b (2.0)]' new.md
    [ "$(grep -c 'Copyright (c) Somebody' new.md)" -eq 2 ]
    run ! grep -F 'raw.git' new.md
}

@test "the part maintained by hand survives, however often the file is generated" {
    build report.md
    grep -qxF 'by hand: & \1 $x' new.md
    build report.md new.md again.md
    cmp new.md again.md
}

@test "e-mail addresses are left out, names of authors stay" {
    build report.md
    run ! grep -F '@example.org' new.md
    [ "$(grep -c '^\*\*Authors\*\*: Jane Doe$' new.md)" -eq 2 ]
    [ "$(grep -c '^\*\*Authors' new.md)" -eq 2 ]
}

@test "another date and revision are no difference" {
    build report.md
    report 12/18/26 2222222 "pkg-a (1.0)|MIT" "@org/pkg-b (2.0)|ISC" > later.md
    build later.md current.md later-file.md
    run ! cmp new.md later-file.md
    run -0 python3 "${TOOL}" compare new.md later-file.md
    [ -z "${output}" ]
}

@test "added and removed components and other licenses are named" {
    build report.md
    report 12/18/26 2222222 "pkg-a (1.0)|GPL-3.0-only" "pkg-c (3.0)|MIT" > later.md
    build later.md current.md later-file.md
    run -1 python3 "${TOOL}" compare new.md later-file.md
    [[ "${output}" == *"- pkg-c (3.0): MIT"* ]]
    [[ "${output}" == *"Removed (1):"*"- @org/pkg-b (2.0): ISC"* ]]
    [[ "${output}" == *"- pkg-a (1.0): MIT -> GPL-3.0-only"* ]]
}

@test "a changed text alone is a difference too" {
    build report.md
    sed 's/Copyright (c) Somebody/Copyright (c) Somebody Else/' new.md > other.md
    run -1 python3 "${TOOL}" compare new.md other.md
    [[ "${output}" == *"a text or a detail differs"* ]]
}

# refused <text in the error>: nothing was written, the output is as it was
refused() {
    echo untouched > new.md
    run -2 build report.md "${2:-current.md}"
    echo "${output}"
    [[ "${output}" == *"$1"* ]]
    [ "$(cat new.md)" = untouched ]
}

# anchors: GitHub's anchors of the headings of the markdown on stdin, in order
anchors() {
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import third_party_licenses as t; print("\n".join(a for _, a in t.headings(sys.stdin.read())))' "${ROOT}/.github/scripts"
}

# dangling <file>: the links of the file to an anchor that no heading has
dangling() {
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import third_party_licenses as t
text = open(sys.argv[2], encoding="utf-8").read()
names = {a for _, a in t.headings(text)}
print("\n".join(l for l in t.links(text) if l not in names))' "${ROOT}/.github/scripts" "$1"
}

@test "a heading's anchor is GitHub's: ' : ' leaves two dashes, @scope/name, dots and marks go" {
    run -0 anchors <<'EOF'
### [Flink : Annotations (1.20.4)](https://flink.apache.org/)
### [@babel/runtime (7.29.2)](https://babel.dev/)
### [Jackson datatype: JSR310 (2.18.2)](https://example.org/)
### snake_case _emph_ `code` and *star*
### Notice File(s)
## Python packages a Dockerfile installs ##
EOF
    [ "${output}" = "flink--annotations-1204
babelruntime-7292
jackson-datatype-jsr310-2182
snake_case-emph-code-and-star
notice-files
python-packages-a-dockerfile-installs" ]
}

@test "a repeated heading gets -1, -2 appended, and an anchor taken already is not given twice" {
    run -0 anchors <<'EOF'
### Package Info
### Package Info
### Package Info-1
### Package Info
EOF
    [ "${output}" = "package-info
package-info-1
package-info-1-1
package-info-2" ]
}

@test "a heading inside a code block is no heading" {
    run -0 anchors <<'EOF'
## Licenses
```
## Licenses
```
    ## indented
## Licenses
EOF
    [ "${output}" = "licenses
licenses-1" ]
}

@test "every link of the generated table leads to its component's heading, also for repeated names" {
    report 12/17/26 1111111 "Flink : Annotations (1.20.4)|Apache-2.0" "@org/pkg-b (2.0)|ISC" \
        "Declared Licenses (1.0)|MIT" "pkg.dots (1.2.3)|MIT" > report.md
    build report.md
    grep -qxF '**[Flink : Annotations (1.20.4)](#flink--annotations-1204)**|Apache-2.0|-' new.md
    grep -qxF '**[@org/pkg-b (2.0)](#orgpkg-b-20)**|ISC|-' new.md
    # the component's heading comes after two "#### Declared Licenses"
    grep -qxF '**[Declared Licenses (1.0)](#declared-licenses-10)**|MIT|-' new.md
    grep -qxF '**[pkg.dots (1.2.3)](#pkgdots-123)**|MIT|-' new.md
    run -0 dangling new.md
    [ -z "${output}" ]
}

@test "a table row whose component has no heading writes no file" {
    report 12/17/26 1111111 "pkg-a (1.0)|MIT" | sed 's/^### \[pkg-a (1.0)\]/### [pkg-a (1.1)]/' > report.md
    refused 'has no heading'
}

@test "an empty report writes no file" {
    : > report.md
    refused 'no single section'
}

@test "a report without components writes no file" {
    report 12/17/26 1111111 > report.md
    refused 'names no component'
}

@test "a report that is cut off writes no file" {
    head -n -8 report.md > cut.md && mv cut.md report.md
    refused 'it is incomplete'
}

@test "a current file without the part by hand is refused, so it can't get lost" {
    echo 'no markers' > without.md
    refused 'MANUAL markers' without.md
}

@test "the committed file is one the generator wrote, with the part by hand" {
    grep -qxF '## Vendored Files' "${FILE}"
    run -0 python3 "${TOOL}" compare "${FILE}" "${FILE}"
    rows="$(grep -cE '^\*\*\[.+\]\(#[^)]*\)\*\*\|' "${FILE}")"
    [ "${rows}" -gt 100 ]
    [ "${rows}" -eq "$(grep -c '^### \[' "${FILE}")" ]
    # every link of the file leads to one of its headings (#1589)
    run -0 dangling "${FILE}"
    [ -z "${output}" ]
}

@test "nothing refers to the old names of the license files" {
    run ! git -C "${ROOT}" grep -nE 'LICENCE|Notice\.md' -- ':!openspec/changes' ':!THIRD-PARTY-LICENSES.md' ':!test/bats-unit/third-party-licenses.bats'
    for f in LICENSE NOTICE THIRD-PARTY-LICENSES.md; do [ -s "${ROOT}/${f}" ]; done
}
