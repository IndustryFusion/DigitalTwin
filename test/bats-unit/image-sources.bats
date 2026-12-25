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
#
# The list of the source code the images owe (#1527, point 4), from SBOMs:
# which packages need their source, where it is, and where the license was
# read. Against a stand-in on localhost for deps.dev and every distributor; it
# records every request. The nightly's run over the real images is the real
# test.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

TOOL="${BATS_TEST_DIRNAME}/../../.github/scripts/image-sources.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    cat > hub.py <<'PY'
import http.server, json, os, gzip
DEPS = json.loads(os.environ.get('DEPS', '{}'))
class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def answer(self, status, body=b''):
        self.send_response(status); self.end_headers(); self.wfile.write(body if isinstance(body, bytes) else body.encode())
    def do_HEAD(self): self.do_GET()
    def do_GET(self):
        open('calls', 'a').write(f'{self.command} {self.path}\n')
        p = self.path
        if p.startswith('/deps/'):
            if os.environ.get('DEPS_DOWN'): return self.answer(503)
            name = p.split('/packages/')[1].split('/versions/')[0]
            return self.answer(200, json.dumps({'licenses': DEPS.get(name, [])})) if name in DEPS else self.answer(404)
        if p.startswith('/snapshot/mr/package/bash/'):
            return self.answer(200, json.dumps({'fileinfo': {'abc123': [{'name': 'bash_5.2.orig.tar.gz'}]}}))
        if p.startswith('/maven/') and p.endswith('.pom'):
            return self.answer(200, '<project><licenses><license><name>Eclipse Public License 2.0</name></license></licenses></project>') if 'declared' in p else self.answer(404)
        if p.startswith('/maven/') and p.endswith('-sources.jar'):
            return self.answer(200) if 'nosource' not in p else self.answer(404)
        if p.startswith('/ubi/') and p.endswith('repomd.xml'):
            return self.answer(200, '<repomd><data type="primary"><location href="repodata/primary.xml.gz"/></data></repomd>') if '/ubi9/9/x86_64/baseos/' in p else self.answer(404)
        if p.startswith('/ubi/') and p.endswith('primary.xml.gz'):
            return self.answer(200, gzip.compress(b'<package type="rpm"><checksum type="sha256" pkgid="YES">f00d</checksum><location href="Packages/g/glibc-2.34-1.el9.src.rpm"/></package>'))
        if p == '/ubi/ubi9/9/x86_64/baseos/source/SRPMS/Packages/g/gnutls-3.8.10-9.el9_8.src.rpm': return self.answer(200)
        return self.answer(404)
server = http.server.HTTPServer(('127.0.0.1', 0), Stub)
open('port', 'w').write(str(server.server_port)); server.serve_forever()
PY
    cat > table.json <<'JSON'
{"entries": [
  {"type": "maven", "name": "named-by-module/.*", "versions": "1\\.0", "license": "Apache-2.0", "evidence": "https://example.org/LICENSE"},
  {"type": "maven", "name": "jrt-fs/jrt-fs", "versions": "21\\..*", "license": "GPL-2.0-only WITH Classpath-exception-2.0", "evidence": "https://example.org/gplv2+ce", "covered_by": "jdk:.*"}
], "bundles": [
  {"type": "pypi", "name": "wheel-with-runtime", "versions": "1\\.0", "parts": [
    {"name": "libruntime", "version": "8.3.1", "license": "GPL-3.0-or-later WITH GCC-exception-3.1",
     "evidence": "https://example.org/wheel/LICENSE.txt", "source": "https://example.org/gcc-8.3.1.src.rpm"},
    {"name": "libpermissive", "version": "0.3", "license": "BSD-3-Clause", "evidence": "https://example.org/LICENSE"}]}
, {"type": "pypi", "name": "carries-its-own", "versions": "4\\.2\\d", "parts": [
    {"name": "own-part", "version": "{version}", "license": "MPL-2.0",
     "evidence": "https://example.org/{version}/NOTICE", "source": "https://example.org/own-{version}.tar.gz"}]},
  {"type": "pypi", "name": "carries-its-own", "versions": "4\\.10", "parts": []}
], "exceptions": [
  {"type": "maven", "name": "org.example/nosource-excepted", "versions": "1\\.0", "reason": "reviewed: the reason"}
], "licenses": [
  {"type": "maven", "name": "org.example/misread", "versions": "2\\.0", "license": "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0",
   "evidence": "https://example.org/misread/LICENSE"}
], "complete": [
  {"type": "maven", "name": "org.example/gpl-lib", "versions": "1\\.0", "upstream": "https://example.org/gpl-lib/archive/v{version}.tar.gz",
   "evidence": "https://example.org/gpl-lib/LICENSE"},
  {"type": "maven", "name": "misnamed/misnamed", "versions": "4\\.0", "upstream": "https://example.org/misnamed/{version}.tar.gz",
   "pom": "https://example.org/maven/org/real/misnamed/{version}/misnamed-{version}.pom", "evidence": "https://example.org/misnamed/LICENSE"}
]}
JSON
    export SOURCES_TABLE="${PWD}/table.json"
}

# hub [DEPS json]: the stand-in, with what deps.dev knows
hub() {
    rm -f port calls
    DEPS="${1:-{\}}" python3 hub.py 3>&- &
    HUB_PID=$!
    for _ in $(seq 50); do [ -s port ] && break; sleep 0.1; done
    base="http://127.0.0.1:$(cat port)"
    export DEPS_DEV="${base}/deps" SNAPSHOT_DEBIAN="${base}/snapshot" UBI_SOURCES="${base}/ubi" MAVEN_CENTRAL="${base}/maven" \
        LAUNCHPAD="${base}/lp" NPM_REGISTRY="${base}/npm" PYPI="${base}/pypi" GOPROXY_URL="${base}/go"
}
teardown() { [ -z "${HUB_PID:-}" ] || kill "${HUB_PID}" 2> /dev/null || true; }

# sbom <file> <purl|license>...: an SPDX SBOM with those packages
sbom() {
    local file=$1; shift
    python3 -c '
import json, sys
packages = [{"name": p.split("|")[0], "licenseDeclared": p.split("|")[1],
             "externalRefs": [{"referenceType": "purl", "referenceLocator": p.split("|")[0]}]} for p in sys.argv[2:]]
json.dump({"packages": packages}, open(sys.argv[1], "w"))' "${file}" "$@"
}

list() { python3 "${TOOL}" list --out list.json "$@"; }
field() { jq -r --arg k "$1" "$2" list.json; }

@test "a GPL package of the base system gets its exact source, a permissive one is only listed" {
    hub
    sbom a.json 'pkg:deb/debian/bash@5.2-1?upstream=bash%405.2-1|GPL-3.0-or-later' 'pkg:deb/debian/zlib@1.2|Zlib'
    run -0 list --sbom app=a.json
    [ "$(jq -r '.packages[]|select(.key[1]=="bash")|.decision' list.json)" = "needs source" ]
    [ "$(jq -r '.packages[]|select(.key[1]=="bash")|.sources[0].url' list.json)" = "${SNAPSHOT_DEBIAN}/file/abc123" ]
    [ "$(jq -r '.packages[]|select(.key[1]=="zlib")|.decision' list.json)" = "no source needed" ]
    run ! grep '/zlib/' calls
}

@test "a package whose license nobody names counts as needing its source" {
    hub
    sbom a.json 'pkg:rpm/redhat/glibc@2.34-1.el9?upstream=glibc-2.34-1.el9.src.rpm|NOASSERTION'
    run -0 list --sbom app=a.json
    [ "$(jq -r '.packages[0].decision' list.json)" = "unknown" ]
    [ "$(jq -r '.packages[0].sources[0].sha256' list.json)" = "f00d" ]
}

@test "a library's license comes from deps.dev, else from its own declaration" {
    hub '{"org.example%3Aa": ["MIT"], "org.example%3Adeclared": ["non-standard"]}'
    sbom a.json 'pkg:maven/org.example/a@1.0|' 'pkg:maven/org.example/declared@1.0|'
    run -0 list --sbom app=a.json
    [ "$(jq -r '.packages[]|select(.key=="org.example/a")|"\(.from) \(.decision)"' list.json)" = "deps.dev no source needed" ]
    [ "$(jq -r '.packages[]|select(.key=="org.example/declared")|.from' list.json)" = "declared by the package at its registry" ]
    [ "$(jq -r '.packages[]|select(.key=="org.example/declared")|.decision' list.json)" = "needs source" ]
}

@test "deps.dev only gets the package's name and version" {
    hub '{"org.example%3Aa": ["MIT"]}'
    sbom a.json 'pkg:maven/org.example/a@1.0|'
    run -0 list --sbom app=a.json
    [ "$(grep '^GET /deps/' calls)" = "GET /deps/v3/systems/maven/packages/org.example%3Aa/versions/1.0" ]
}

@test "the table names what no registry does, for the versions it holds for only" {
    hub
    sbom a.json 'pkg:maven/named-by-module/x@1.0|' 'pkg:maven/named-by-module/y@2.0|'
    run -1 list --sbom app=a.json --release
    [ "$(jq -r '.packages[]|select(.key=="named-by-module/x")|.from' list.json)" = "table: https://example.org/LICENSE" ]
    [[ "${output}" == *"named-by-module/y 2.0 (app): version outside the table entry named-by-module/.*"* ]]
}

@test "a JDK's source is Adoptium's source archive of the release in the image" {
    hub
    sbom a.json 'pkg:generic/oracle/openjdk@21.0.13.1%2B2-LTS?repository_url=https%3A%2F%2Fgithub.com%2Fadoptium%2Fjdk21u.git|' 'pkg:maven/jrt-fs/jrt-fs@21.0.13.1|'
    run -0 list --sbom app=a.json --release
    [ "$(jq -r '.packages[]|select(.type=="jdk")|.sources[0].url' list.json)" = "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jdk-sources_21.0.13.1_2.tar.gz" ]
    [[ "$(jq -r '.packages[]|select(.key=="jrt-fs/jrt-fs")|.covered[0]' list.json)" == "app: jdk "* ]]
}

@test "a part of the JDK in an image without the JDK's source stops a release" {
    hub
    sbom a.json 'pkg:maven/jrt-fs/jrt-fs@21.0.13.1|'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"not covered in app"* ]]
}

@test "deps.dev that doesn't answer is reported as such, not as no license" {
    DEPS_DOWN=1 hub
    sbom a.json 'pkg:maven/org.example/a@1.0|'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"deps.dev or the registry did not answer"* ]]
}

@test "a release takes the licenses of a list before and doesn't ask deps.dev" {
    hub '{"org.example%3Aa": ["MIT"]}'
    sbom a.json 'pkg:maven/org.example/a@1.0|'
    run -0 list --sbom app=a.json
    mv list.json before.json
    : > calls
    DEPS_DOWN=1 run -0 list --sbom app=a.json --release --licenses-from before.json
    run ! grep '/deps/' calls
    [ "$(jq -r '.packages[0].decision' list.json)" = "no source needed" ]
}

@test "a missing source stops a release and names the package and its images" {
    hub '{"org.example%3Anosource": ["EPL-2.0"]}'
    sbom a.json 'pkg:maven/org.example/nosource@1.0|'
    sbom b.json 'pkg:maven/org.example/nosource@1.0|'
    run -0 list --sbom app=a.json --sbom other=b.json
    run -1 list --sbom app=a.json --sbom other=b.json --release
    [[ "${output}" == *"error: maven org.example/nosource 1.0 (app, other): needs source, and no source of this exact version found"* ]]
}

@test "a reviewed exception lets a release pass and keeps its reason in the list" {
    hub '{"org.example%3Anosource-excepted": ["GPL-2.0-only"]}'
    sbom a.json 'pkg:maven/org.example/nosource-excepted@1.0|' 'pkg:maven/org.example/nosource-excepted@2.0|'
    run -1 list --sbom app=a.json --release
    [ "$(jq -r '.packages[]|select(.version=="1.0")|.exception' list.json)" = "reviewed: the reason" ]
    [ "$(jq -r '.problems|length' list.json)" = 1 ]
    [[ "$(jq -r '.problems[0]' list.json)" == "maven org.example/nosource-excepted 2.0 "* ]]
}

@test "an exception without a reason is refused" {
    hub
    jq '.exceptions[0].reason = " "' table.json > t && mv t table.json
    sbom a.json 'pkg:maven/org.example/a@1.0|MIT'
    run ! list --sbom app=a.json
    [[ "${output}" == *"an exception without a reason"* ]]
}

@test "the table of the repository: every entry names its evidence and a version range" {
    unset SOURCES_TABLE
    run -0 python3 - "${BATS_TEST_DIRNAME}/../../images/sources/table.json" <<'PY'
import json, re, sys
table = json.load(open(sys.argv[1]))
for entry in table['entries']:
    assert entry['evidence'].startswith('https://'), entry
    assert entry['license'] and entry['type'] in ('maven', 'golang', 'npm', 'pypi'), entry
    re.compile(entry['name']); re.compile(entry['versions'])
    assert not re.fullmatch(entry['versions'], ''), entry
    assert not re.fullmatch(entry['versions'], '999.999.999'), f'no version range: {entry}'
    assert 'source' in entry or 'covered_by' in entry or not re.search(r'GPL|EPL|MPL|CDDL', entry['license']), entry
for entry in table['exceptions']:
    assert entry['reason'].strip(), entry
for entry in table['bundles']:
    re.compile(entry['name']); assert not re.fullmatch(entry['versions'], '999.999.999'), entry
    for part in entry['parts']:
        assert part['evidence'].startswith('https://') and part['license'] and part['version'], part
        assert part.get('source') or not re.search(r'GPL|EPL|MPL|CDDL', part['license']), part
PY
}


@test "a part a package bundles is a package of its own, with its source" {
    hub '{"wheel-with-runtime": ["BSD-3-Clause"]}'
    sbom a.json 'pkg:pypi/wheel-with-runtime@1.0|'
    sbom b.json 'pkg:pypi/wheel-with-runtime@1.0|'
    run -0 list --sbom app=a.json --sbom other=b.json --release
    [ "$(jq -r '.packages[]|select(.key=="libruntime")|"\(.type) \(.version) \(.decision)"' list.json)" = "bundled 8.3.1 needs source" ]
    [ "$(jq -r '.packages[]|select(.key=="libruntime")|.sources[0].url' list.json)" = "https://example.org/gcc-8.3.1.src.rpm" ]
    [ "$(jq -r '.packages[]|select(.key=="libruntime")|.bundled_in|join(",")' list.json)" = "pypi wheel-with-runtime 1.0" ]
    [ "$(jq -r '.packages[]|select(.key=="libruntime")|.images|join(",")' list.json)" = "app,other" ]
    [ "$(jq -r '.packages[]|select(.key=="libpermissive")|.decision' list.json)" = "no source needed" ]
}

@test "a part whose source is the package's own follows the package's version" {
    hub '{"carries-its-own": ["Apache-2.0"]}'
    sbom a.json 'pkg:pypi/carries-its-own@4.20|NOASSERTION'
    sbom b.json 'pkg:pypi/carries-its-own@4.21|NOASSERTION'
    run -0 list --sbom app=a.json --sbom web=b.json --release
    [ "$(jq -r '.packages[]|select(.key=="own-part")|"\(.version) \(.images[0]) \(.sources[0].url) \(.from)"' list.json)" = \
"4.20 app https://example.org/own-4.20.tar.gz table: https://example.org/4.20/NOTICE
4.21 web https://example.org/own-4.21.tar.gz table: https://example.org/4.21/NOTICE" ]
}

@test "a package has several entries: a version without the part is no problem, one outside all of them is" {
    hub '{"carries-its-own": ["Apache-2.0"]}'
    sbom a.json 'pkg:pypi/carries-its-own@4.10|NOASSERTION'
    run -0 list --sbom app=a.json --release
    [ "$(jq '[.packages[]|select(.type=="bundled")]|length' list.json)" -eq 0 ]
    sbom a.json 'pkg:pypi/carries-its-own@5.0|NOASSERTION'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"carries-its-own 5.0 (app): version outside the bundles entry"* ]]
}

@test "a package in a version the bundles entry does not hold for stops a release" {
    hub '{"wheel-with-runtime": ["BSD-3-Clause"]}'
    sbom a.json 'pkg:pypi/wheel-with-runtime@2.0|'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"wheel-with-runtime 2.0 (app): version outside the bundles entry wheel-with-runtime"* ]]
    [ "$(jq -r '[.packages[]|select(.type=="bundled")]|length' list.json)" = 0 ]
}

@test "a Red Hat source the index no longer names is taken from where it was; one that is gone is a problem" {
    hub
    sbom a.json 'pkg:rpm/redhat/gnutls@3.8.10-9.el9_8?upstream=gnutls-3.8.10-9.el9_8.src.rpm|LGPL-2.1-or-later'
    run -0 list --sbom app=a.json --release
    [ "$(jq -r '.packages[0].sources[0].url' list.json)" = "${UBI_SOURCES}/ubi9/9/x86_64/baseos/source/SRPMS/Packages/g/gnutls-3.8.10-9.el9_8.src.rpm" ]
    [ "$(jq -r '.packages[0].sources[0].sha256' list.json)" = null ]
    sbom a.json 'pkg:rpm/redhat/gnutls@3.8.10-8.el9_8?upstream=gnutls-3.8.10-8.el9_8.src.rpm|LGPL-2.1-or-later'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"gnutls-3.8.10-8.el9_8.src.rpm"*"no source of this exact version found"* ]]
}

@test "a Maven package under the GPL only gets its complete source: sources jar, .pom and the upstream tag" {
    hub
    sbom a.json 'pkg:maven/org.example/gpl-lib@1.0|LGPL-2.1-only'
    run -0 list --sbom app=a.json --release
    [ "$(field x '.packages[0].sources|map(.name)|join(" ")')" = "gpl-lib-1.0-sources.jar gpl-lib-1.0.pom v1.0.tar.gz" ]
    [ "$(field x '.packages[0].sources[2].url')" = "https://example.org/gpl-lib/archive/v1.0.tar.gz" ]
    [ "$(field x '.packages[0].sources[1].url')" = "${MAVEN_CENTRAL}/org/example/gpl-lib/1.0/gpl-lib-1.0.pom" ]
    [ "$(field x '.packages[0].complete')" = "https://example.org/gpl-lib/LICENSE" ]
}

@test "a Maven package under the GPL only with just its sources jar stops a release" {
    hub
    sbom a.json 'pkg:maven/org.example/gpl-other@3.1|GPL-2.0-only WITH Classpath-exception-2.0'
    run -1 list --sbom app=a.json --release
    [[ "${output}" == *"maven org.example/gpl-other 3.1 (app): under the GPL or LGPL only, and only its sources jar is known"* ]]
    sbom b.json 'pkg:maven/org.example/gpl-lib@2.0|LGPL-2.1-only'
    run -1 list --sbom app=b.json --release
    [[ "${output}" == *"org.example/gpl-lib 2.0 (app): version outside the complete entry org.example/gpl-lib"* ]]
}

@test "a package one may take under a license other than the GPL keeps its sources jar only" {
    hub
    sbom a.json 'pkg:maven/org.example/dual@1.0|(EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0)' \
                'pkg:maven/org.example/tri@1.0|MPL-1.1 OR LGPL-2.1-or-later OR Apache-2.0' \
                'pkg:maven/org.example/gpl-and-mit@1.0|MIT AND LGPL-2.1-only'
    run -1 list --sbom app=a.json --release
    [ "$(field x '.packages[]|select(.key=="org.example/dual")|.sources|map(.name)|join(" ")')" = "dual-1.0-sources.jar" ]
    [ "$(field x '.packages[]|select(.key=="org.example/tri")|.sources|length')" = 1 ]
    [[ "${output}" != *"org.example/dual"* && "${output}" != *"org.example/tri"* ]]
    # AND leaves no choice: the LGPL part is owed in full
    [[ "${output}" == *"org.example/gpl-and-mit 1.0 (app): under the GPL or LGPL only"* ]]
}

@test "the table corrects a license the SBOM reads with AND, and names its evidence" {
    hub
    sbom a.json 'pkg:maven/org.example/misread@2.0|EPL-2.0 AND (GPL-2.0-only WITH Classpath-exception-2.0)' \
                'pkg:maven/org.example/misread@3.0|EPL-2.0 AND (GPL-2.0-only WITH Classpath-exception-2.0)'
    run -1 list --sbom app=a.json --release
    [ "$(field x '.packages[]|select(.version=="2.0")|.licenses[0]')" = "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0" ]
    [ "$(field x '.packages[]|select(.version=="2.0")|.from')" = "table, corrected: https://example.org/misread/LICENSE" ]
    [ "$(field x '.packages[]|select(.version=="2.0")|.sources|length')" = 1 ]
    [[ "${output}" != *"misread 2.0"* ]]
    [[ "${output}" == *"org.example/misread 3.0 (app): version outside the licenses entry org.example/misread"* ]]
}

@test "the repository's licenses and complete entries name evidence, a version range and the upstream at {version}" {
    unset SOURCES_TABLE
    run -0 python3 - "${BATS_TEST_DIRNAME}/../../images/sources/table.json" <<'PY'
import json, re, sys
table = json.load(open(sys.argv[1]))
assert table['licenses'] and table['complete'], 'both sections are there'
for entry in table['licenses'] + table['complete']:
    assert entry['type'] == 'maven' and entry['evidence'].startswith('https://'), entry
    re.compile(entry['name'])
    assert not re.fullmatch(entry['versions'], '') and not re.fullmatch(entry['versions'], '999.999.999'), entry
for entry in table['licenses']:
    assert ' OR ' in entry['license'], f'a correction offers a choice: {entry}'
for entry in table['complete']:
    assert entry['upstream'].startswith('https://') and '{version}' in entry['upstream'], entry
    assert '{version}' in entry.get('pom', '{version}'), entry
PY
}

@test "where the SBOM names a group wrongly, the complete entry names the .pom" {
    hub
    sbom a.json 'pkg:maven/misnamed/misnamed@4.0|GPL-2.0-only'
    run -0 list --sbom app=a.json --release
    [ "$(field x '.packages[0].sources[1].url')" = "https://example.org/maven/org/real/misnamed/4.0/misnamed-4.0.pom" ]
    [ "$(field x '.packages[0].sources[2].url')" = "https://example.org/misnamed/4.0.tar.gz" ]
}
