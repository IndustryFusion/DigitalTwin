#!/usr/bin/env bats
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
# nvm in the flink-sql-gateway image (#1665): from the release archive of its
# tag, downloaded with retries and checked by its sha256; nothing in the install
# reaches the network. The install step of the Dockerfile itself runs here, with
# a stand-in for curl.

# shellcheck disable=SC2016  # the Dockerfile's text, not expanded here
bats_require_minimum_version 1.5.0
DOCKERFILE="${BATS_TEST_DIRNAME}/../../FlinkSqlGateway/Dockerfile"

setup() {
    # the RUN step that installs nvm, with the build's /tmp in the test's directory
    sed -n '/^RUN curl .*nvm\.tar\.gz/,/rm -f \/tmp\/nvm\.tar\.gz$/p' "${DOCKERFILE}" \
        | sed 's/^RUN //; s#/tmp/#'"${BATS_TEST_TMPDIR}"'/#g' > "${BATS_TEST_TMPDIR}/step.sh"
    mkdir -p "${BATS_TEST_TMPDIR}/bin" "${BATS_TEST_TMPDIR}/home" "${BATS_TEST_TMPDIR}/src/nvm-0.39.1"
    echo 'nvm() { echo 0.39.1; }' > "${BATS_TEST_TMPDIR}/src/nvm-0.39.1/nvm.sh"
    tar -czf "${BATS_TEST_TMPDIR}/archive.tar.gz" -C "${BATS_TEST_TMPDIR}/src" nvm-0.39.1
    # curl -o <file> <url>: copies the archive and records the URL
    cat > "${BATS_TEST_TMPDIR}/bin/curl" <<SH
#!/bin/bash
out=""; while [ \$# -gt 0 ]; do case "\$1" in -o) out=\$2; shift 2 ;; *) echo "\$1" >> "${BATS_TEST_TMPDIR}/curl.args"; shift ;; esac; done
cp "${BATS_TEST_TMPDIR}/archive.tar.gz" "\$out"
SH
    chmod +x "${BATS_TEST_TMPDIR}/bin/curl"
}

run_step() {  # run_step <sha256>
    HOME="${BATS_TEST_TMPDIR}/home" PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" NVM_VERSION=0.39.1 NVM_SHA256="$1" \
        bash -e "${BATS_TEST_TMPDIR}/step.sh"
}

@test "nvm comes from the release archive of its tag, with retries and a pinned sha256, not from install.sh" {
    run ! grep -Eq '(bash|sh) [^ ]*install\.sh|-o [^ ]*install\.sh' "${DOCKERFILE}"
    run ! grep -q 'raw.githubusercontent.com/nvm-sh' "${DOCKERFILE}"
    grep -Eq '^ARG NVM_SHA256=[0-9a-f]{64}$' "${DOCKERFILE}"
    grep -q 'https://github.com/nvm-sh/nvm/archive/refs/tags/v${NVM_VERSION}.tar.gz' "${DOCKERFILE}"
    grep -q 'curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors -o /tmp/nvm.tar.gz' "${DOCKERFILE}"
    [ -s "${BATS_TEST_TMPDIR}/step.sh" ]
}

@test "the archive with its checksum installs nvm into ~/.nvm, after one download only" {
    run -0 run_step "$(sha256sum "${BATS_TEST_TMPDIR}/archive.tar.gz" | cut -d' ' -f1)"
    [ -s "${BATS_TEST_TMPDIR}/home/.nvm/nvm.sh" ]
    [ ! -e "${BATS_TEST_TMPDIR}/nvm.tar.gz" ]
    [ "$(grep -c '^https://' "${BATS_TEST_TMPDIR}/curl.args")" -eq 1 ]
    grep -qx 'https://github.com/nvm-sh/nvm/archive/refs/tags/v0.39.1.tar.gz' "${BATS_TEST_TMPDIR}/curl.args"
}

@test "an archive with another checksum stops the build and installs nothing" {
    run ! run_step 0000000000000000000000000000000000000000000000000000000000000000
    [ ! -e "${BATS_TEST_TMPDIR}/home/.nvm/nvm.sh" ]
}

@test "the Node.js download of nvm install is tried again" {
    grep -q 'for attempt in 1 2 3 4 5; do nvm install 24 && break' "${DOCKERFILE}"
}
