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
# The source image (#1527, point 4), from the list of image-sources.py: every
# file at its path, compared with the distributor's checksum, in few enough
# layers for Docker, and no tag when something is missing. Against a stand-in
# on localhost for the distributors and the registry; it records every request.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

TOOL="${BATS_TEST_DIRNAME}/../../.github/scripts/source-image.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    mkdir files blobs manifests
    cat > hub.py <<'PY'
import hashlib, http.server, json, os, re
class Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def answer(self, status, body=b'', **headers):
        self.send_response(status)
        for k, v in headers.items(): self.send_header(k.replace('_', '-'), v)
        if 'Content_Length' not in headers: self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD': self.wfile.write(body)
    def handle_any(self):
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        path = self.path.split('?')[0]
        open('calls', 'a').write(f'{self.command} {self.path}\n')
        if path.startswith('/files/'):
            file = 'files/' + path[7:].replace('/', '_')
            if os.path.exists('fail-once'):
                os.remove('fail-once'); return self.answer(503)
            if os.path.exists('limited'):
                os.remove('limited'); return self.answer(429, Retry_After='1')
            if os.path.exists('down'): return self.answer(503)
            return self.answer(200, open(file, 'rb').read()) if os.path.exists(file) else self.answer(404)
        if path == '/token':
            return self.answer(200, b'{"token": "good"}') if self.headers.get('Authorization') == 'Basic dXNlcjpwYXNz' else self.answer(403)
        if os.path.exists('private') and self.headers.get('Authorization') != 'Bearer good':
            return self.answer(401, WWW_Authenticate=f'Bearer realm="http://127.0.0.1:{server.server_port}/token",service="hub"')
        name = path.rsplit('/', 1)[-1]
        if path.endswith('/tags/list'):
            return self.answer(200, json.dumps({'tags': os.listdir('manifests')}).encode())
        if '/blobs/uploads/' in path:
            if self.command == 'POST': return self.answer(202, Location=path + 'one?state=x')
            digest = 'sha256:' + hashlib.sha256(body).hexdigest()
            if f'digest={digest}' not in self.path.replace('%3A', ':'): return self.answer(400)
            open('blobs/' + digest, 'wb').write(body); return self.answer(201)
        kind = 'blobs' if '/blobs/' in path else 'manifests'
        if self.command == 'PUT':
            open(f'{kind}/{name}', 'wb').write(body); return self.answer(201)
        return self.answer(200, open(f'{kind}/{name}', 'rb').read()) if os.path.exists(f'{kind}/{name}') else self.answer(404)
    do_GET = do_HEAD = do_PUT = do_POST = handle_any
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Stub)
open('port', 'w').write(str(server.server_port)); server.serve_forever()
PY
    python3 hub.py 3>&- &
    HUB_PID=$!
    for _ in $(seq 50); do [ -s port ] && break; sleep 0.1; done
    HOST="127.0.0.1:$(cat port)"
    export MAVEN_CENTRAL="http://${HOST}/files/maven" RETRY_WAIT=0.01
    echo gpl > files/bash.tar
    printf 'Format: 3.0\nChecksums-Sha256:\n %s 4 acl.tar\nFiles:\n' "$(echo acl | sha256sum | cut -d' ' -f1)" > files/acl.dsc
    echo acl > files/acl.tar
    echo jar > files/maven_a-sources.jar
    sha1sum files/maven_a-sources.jar | cut -d' ' -f1 > files/maven_a-sources.jar.sha1
}
teardown() { [ -z "${HUB_PID:-}" ] || kill "${HUB_PID}" 2> /dev/null || true; }

# list [jq filter]: the source list of three packages and one that needs no source
list() {
    jq -n --arg u "http://${HOST}/files" --arg sum "$(sha256sum files/bash.tar | cut -d' ' -f1)" '{problems: [], packages: [
      {type: "deb", key: ["debian", "bash"], version: "5.2-1", images: ["app"], licenses: ["GPL-3.0-or-later"], decision: "needs source",
       sources: [{name: "bash.tar", url: ($u + "/bash.tar"), sha256: $sum}]},
      {type: "deb", key: ["ubuntu", "acl"], version: "2.3", images: ["app", "web"], licenses: ["LGPL-2.1-only"], decision: "needs source",
       sources: [{name: "acl.dsc", url: ($u + "/acl.dsc")}, {name: "acl.tar", url: ($u + "/acl.tar")}]},
      {type: "maven", key: "org.x/a", version: "1.0", images: ["app"], licenses: ["EPL-2.0"], decision: "needs source",
       sources: [{name: "a-sources.jar", url: ($u + "/maven/a-sources.jar")}]},
      {type: "deb", key: ["debian", "zlib"], version: "1.2", images: ["app"], licenses: ["Zlib"], decision: "no source needed"}
    ]}' | jq "${1:-.}" > list.json
}
push() { python3 "${TOOL}" --plain-http --list list.json --to "${HOST}/x/sources:$1" "${@:2}"; }

# unpacked <tag>: the content of the image in ./image, layer by layer as Docker does
unpacked() {
    rm -rf image; mkdir image
    local digest
    for digest in $(jq -r '.layers[].digest' "manifests/$1"); do
        # Docker refuses a layer that has a path twice; tar doesn't
        [ -z "$(tar -tf "blobs/${digest}" | sort | uniq -d)" ] || { echo "a path twice in ${digest}"; return 1; }
        tar -xf "blobs/${digest}" -C image
    done
}

@test "the image holds each file at its path, and the index says what was compared" {
    list
    run -0 push v1
    unpacked v1
    cmp files/bash.tar image/sources/deb/bash/5.2-1/bash.tar
    cmp files/acl.tar image/sources/deb/acl/2.3/acl.tar
    cmp files/maven_a-sources.jar image/sources/maven/org.x/a/1.0/a-sources.jar
    index() { jq -r "$1" image/sources/index.json; }
    [ "$(index '[.packages[].package] | sort | join(",")')" = "acl,bash,org.x/a" ]
    [ "$(index '.packages[]|select(.package=="acl")|.images|join(",")')" = "app,web" ]
    [ "$(index '.packages[].files[]|select(.path=="/sources/deb/acl/2.3/acl.tar")|.checked')" = "sha256 of the distributor" ]
    [ "$(index '.packages[].files[]|select(.path|endswith("a-sources.jar"))|.checked')" = "sha1 of the distributor" ]
    [ "$(index '.packages[].files[]|select(.path|endswith("acl.dsc"))|.checked')" = "the distributor gives no checksum" ]
    [ "$(index '.packages[].files[]|select(.path|endswith("bash.tar"))|.sha256')" = "$(sha256sum files/bash.tar | cut -d' ' -f1)" ]
}

@test "the layers match the config, as Docker checks when it pulls" {
    list
    run -0 push v1
    local config
    config="$(jq -r .config.digest manifests/v1)"
    [ "$(jq -c '[.layers[].digest]' manifests/v1)" = "$(jq -c .rootfs.diff_ids "blobs/${config}")" ]
}

@test "many packages stay within the layers Docker takes" {
    # shellcheck disable=SC2016  # jq's variable
    list '.packages = [range(400) as $i | .packages[0] | .key[1] = "p\($i)" | .sources[0].url += "?\($i)"]'
    run -0 push v1
    [ "$(jq '.layers|length' manifests/v1)" -le 89 ]
    unpacked v1
    [ "$(find image/sources/deb -name bash.tar | wc -l)" -eq 400 ]
    run -1 push v2 --groups 101
    [[ "$output" == *"1 to 100"* ]]
}

@test "a second image takes unchanged groups over: only the changed package is fetched and uploaded" {
    list
    run -0 push nightly-2026-12-20
    : > calls
    echo new > files/bash2.tar
    list '.packages[0].version = "5.2-2" | .packages[0].sources = [{name: "bash2.tar", url: (.packages[0].sources[0].url | sub("bash.tar"; "bash2.tar"))}]'
    run -0 push nightly-2026-12-21 --earlier newest-nightly
    [ "$(grep -c '^GET /files/' calls)" -eq 1 ]
    grep -q '^GET /files/bash2.tar' calls
    unpacked nightly-2026-12-21
    cmp files/bash2.tar image/sources/deb/bash/5.2-2/bash2.tar
    [ ! -e image/sources/deb/bash/5.2-1 ]
    [ "$(jq -r '.packages[].files[]|select(.path|endswith("acl.tar"))|.checked' image/sources/index.json)" = "sha256 of the distributor" ]
}

@test "the newest nightly is taken, never this run's own tag or a release" {
    list
    run -0 push nightly-2026-12-19
    cp manifests/nightly-2026-12-19 manifests/v9
    : > calls
    run -0 push nightly-2026-12-21 --earlier newest-nightly
    grep -q '^GET /v2/x/sources/manifests/nightly-2026-12-19' calls
    run ! grep -q '^GET /files/' calls
}

@test "a file with another checksum is named and no tag is written" {
    list
    echo tampered > files/bash.tar
    echo tampered > files/acl.tar
    run -1 push v1
    [[ "$output" == *"/sources/deb/bash/5.2-1/bash.tar: sha256 is"* ]]
    [[ "$output" == *"/sources/deb/acl/2.3/acl.tar: sha256 is"* ]]
    [ ! -e manifests/v1 ]
}

@test "a file that is gone is named and no tag is written" {
    list
    rm files/acl.tar
    run -1 push v1
    [[ "$output" == *"/sources/deb/acl/2.3/acl.tar: "*"HTTP 404"* ]]
    [ ! -e manifests/v1 ]
}

@test "a distributor that fails once is asked again" {
    list
    touch fail-once
    run -0 push v1
    [ -s manifests/v1 ]
}

@test "a list with a problem gives no image" {
    list '.problems = ["deb foo 1 (app): unknown, and no source of this exact version found"]'
    run -1 push v1
    [[ "$output" == *"deb foo 1"* ]]
    [ ! -e calls ]
}

@test "a name can't leave its directory" {
    list '.packages[0].sources[0].name = "../../../etc/passwd" | .packages[0].version = ".."'
    run -0 push v1
    for l in $(jq -r '.layers[].digest' manifests/v1); do tar -tf "blobs/${l}"; done > names
    [ "$(wc -l < names)" -eq 5 ]
    run ! grep -E '(^|/)\.\.(/|$)|^/' names
}

@test "a private registry gets a token for the credentials; without them it fails" {
    list
    touch private
    run -1 push v1
    REGISTRY_USERNAME=user REGISTRY_PASSWORD=pass run -0 push v1
    [ -s manifests/v1 ]
    [[ "$output" != *pass* ]]
}

@test "a distributor that limits the rate is waited for as long as it asks" {
    list '.packages |= .[:1]'
    touch limited
    SECONDS=0
    run -0 push v1
    [[ "$output" == *"again in 1 s: "*"/files/bash.tar: HTTP Error 429"* ]]
    [ "$SECONDS" -ge 1 ]
}

@test "a distributor that is down is given up after ten files, not asked for each" {
    # shellcheck disable=SC2016  # jq's variable
    list '.packages = [range(60) as $i | .packages[0] | .key[1] = "p\($i)" | .sources[0].url += "?\($i)"]'
    touch down
    run -1 push v1
    [[ "$output" == *"given up, its server failed"* ]]
    [ "$(grep -c '^GET /files/' calls)" -le 98 ]   # 10 files and the 4 at a time, 7 times each
    [ ! -e manifests/v1 ]
}

@test "a run after a failed one goes on: what was pushed is not fetched again" {
    list
    mv files/acl.tar kept
    run -1 push v1 --state state.json
    [ "$(jq length state.json)" -ge 1 ]
    mv kept files/acl.tar
    : > calls
    run -0 push v1 --state state.json
    run ! grep -q '^GET /files/bash.tar' calls
    grep -q '^GET /files/acl.tar' calls
    unpacked v1
    cmp files/bash.tar image/sources/deb/bash/5.2-1/bash.tar
    [ "$(jq '[.packages[].files[]|select(.sha256 and .checked)]|length' image/sources/index.json)" -eq 4 ]
}

@test "a layer the registry no longer has is made again" {
    list
    run -0 push v1 --state state.json
    rm blobs/* manifests/*
    run -0 push v1 --state state.json
    unpacked v1
    cmp files/bash.tar image/sources/deb/bash/5.2-1/bash.tar
}

@test "the workflow by hand: only from main, only a nightly, all nine images" {
    local workflow="${BATS_TEST_DIRNAME}/../../.github/workflows/source-image.yaml"
    python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["jobs"]["images"]["steps"][1]["run"])' "${workflow}" > names.sh
    cd "${BATS_TEST_DIRNAME}/../.."
    export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/out"
    names() { GITHUB_REF="$1" TAG="$2" bash "${BATS_TEST_TMPDIR}/names.sh"; }
    run -0 names refs/heads/main nightly-2026-12-20
    [ "$(sed 's/^images=//' "${GITHUB_OUTPUT}" | wc -w)" -eq 9 ]
    [[ "$output" == *"ibn40/kafka-bridge:nightly-2026-12-20"* ]]
    [[ "$output" != *digitaltwin-sources* ]]
    run -1 names refs/heads/other nightly-2026-12-20
    run -1 names refs/heads/main latest
    run -1 names refs/heads/main v1.0.0
    run -1 names refs/heads/main 'nightly-2026-12-20 x'
}

@test "a package that Debian and Ubuntu have in the same version is there twice, side by side" {
    echo ubuntu > files/ubuntu_bash.tar
    list '.packages += [.packages[0] | .key[0] = "ubuntu" | .images = ["web"]
          | .sources = [{name: "bash.tar", url: (.sources[0].url | sub("bash.tar"; "ubuntu/bash.tar"))}]]'
    run -0 push v1
    unpacked v1
    cmp files/bash.tar image/sources/deb/bash/5.2-1/bash.tar
    cmp files/ubuntu_bash.tar image/sources/deb/bash/5.2-1_ubuntu/bash.tar
    [ "$(jq -r '.packages[]|select(.images==["web"])|.files[0].path' image/sources/index.json)" = /sources/deb/bash/5.2-1_ubuntu/bash.tar ]
}

@test "a path that would be there twice ends the run before anything is pushed" {
    list '.packages[0].sources += [.packages[0].sources[0] | .url += "?other"]'
    run -1 push v1
    [[ "$output" == *"/sources/deb/bash/5.2-1/bash.tar would be in the image twice"* ]]
    [ "$(find blobs manifests -type f | wc -l)" -eq 0 ]
}

@test "a Red Hat source is at its package's name and version" {
    list '.packages[0] |= (.type = "rpm" | .key = ["redhat", "gnutls-utils-3.8.10-9.el9_8.src.rpm"] | .version = "gnutls-utils-3.8.10-9.el9_8.src.rpm"
          | .sources[0].name = "gnutls-utils-3.8.10-9.el9_8.src.rpm")'
    run -0 push v1
    unpacked v1
    cmp files/bash.tar image/sources/rpm/gnutls-utils/3.8.10-9.el9_8/gnutls-utils-3.8.10-9.el9_8.src.rpm
    [ "$(jq -r '.packages[]|select(.type=="rpm")|"\(.package) \(.version)"' image/sources/index.json)" = "gnutls-utils 3.8.10-9.el9_8" ]
}
