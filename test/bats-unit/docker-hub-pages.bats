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
# The Docker Hub pages of our images (#1527): the texts in images/hub, and the
# script that sets them, against a stand-in for Docker Hub's API.

# shellcheck disable=SC2016,SC2030,SC2031  # literal text; bats runs each test in a subshell
bats_require_minimum_version 1.5.0

ROOT="${BATS_TEST_DIRNAME}/../.."
PAGES="${ROOT}/.github/scripts/docker_hub_pages.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    export DOCKER_USERNAME=user DOCKER_PASSWORD=secret-token DOCKER_HUB_API=http://127.0.0.1:9
}

teardown() {
    [ -z "${HUB_PID:-}" ] || kill "${HUB_PID}" 2>/dev/null || true
}

# hub [NO_SOURCES|REFUSE=<image>|TRUNCATE=<image>|ALTER=<image>]: starts the stand-in. It
# keeps the pages in pages.json and logs in changes what it was asked to set.
hub() {
    cat > hub.py <<'PY'
import http.server
import json
import os
import sys

mode = sys.argv[1] if len(sys.argv) > 1 else ''
pages = {}


class Hub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def body(self):
        return json.loads(self.rfile.read(int(self.headers['Content-Length'])))

    def do_GET(self):
        parts = self.path.strip('/').split('/')
        if 'tags' in parts:
            found = parts[3] == 'digitaltwin-sources' and mode != 'NO_SOURCES'
            return self.reply(200 if found else 404, {'name': parts[5]})
        self.reply(200, pages.get(parts[3], {'description': None, 'full_description': None}))

    def do_POST(self):
        right = self.body() == {'username': 'user', 'password': 'secret-token'}
        self.reply(200 if right else 401, {'token': 'jwt'})

    def do_PATCH(self):
        name, sent = self.path.strip('/').split('/')[3], self.body()
        with open('changes', 'a') as log:
            log.write(name + '\n')
        if self.headers.get('Authorization') != 'Bearer jwt' or mode == 'REFUSE=' + name:
            return self.reply(403, {'message': 'no'})
        if mode == 'TRUNCATE=' + name:
            sent['full_description'] = sent['full_description'][:50]
        if mode == 'ALTER=' + name:
            sent['full_description'] += '!'
        pages[name] = sent
        with open('pages.json', 'w') as kept:
            json.dump(pages, kept)
        self.reply(200, sent)


server = http.server.HTTPServer(('127.0.0.1', 0), Hub)
with open('port.tmp', 'w') as port:
    port.write(str(server.server_port))
os.rename('port.tmp', 'port')
server.serve_forever()
PY
    python3 hub.py "$@" 3>&- &
    HUB_PID=$!
    for _ in $(seq 100); do
        [ -s port ] && break
        sleep 0.1
    done
    DOCKER_HUB_API="http://127.0.0.1:$(cat port)"
    export DOCKER_HUB_API
}

@test "there is a page for every image we publish, and for the source image" {
    run -0 python3 - "${ROOT}" <<'PY'
import json
import re
import sys
sys.path.insert(0, sys.argv[1] + '/.github/scripts')
import docker_hub_tags
compose = open(sys.argv[1] + '/docker-compose.yml').read()
built = set(re.findall(r'/([a-z-]+):\$\{DOCKER_TAG\}', compose)) | {'scorpio-all-in-one-runner'}
pages = set(json.load(open(sys.argv[1] + '/images/hub/images.json')))
images = set(docker_hub_tags.REPOSITORIES) - {'digitaltwin-sources'}      # it may list the source image, too
assert built == images, built ^ images
assert pages == built | {'digitaltwin-sources'}, pages ^ built
PY
}

@test "every image's page has each part, no placeholder left, and keeps Docker Hub's limits" {
    for name in $(python3 "${PAGES}" list); do
        [ "${name}" != digitaltwin-sources ] || continue
        page=$(python3 "${PAGES}" render "${name}")
        for part in "# ${name}" '**Source repository:** https://github.com/IndustryFusion/' '## Tags' \
                    'first official release' 'The newest release; never a release candidate.' 'The newest nightly, a test build.' '## License' \
                    'Apache License 2.0' '/licenses' 'its SBOM' '## Source code' \
                    'ibn40/digitaltwin-sources:<tag>' '/sources/index.json' '## Help' 'DigitalTwin/issues' \
                    '**Documentation:** the [project manual](https://industryfusion.github.io/DigitalTwin/)' \
                    '| `v<version>-rc<n>` | A release candidate' '(https://hub.docker.com/r/ibn40/digitaltwin-sources)'; do
            [[ "${page}" == *"${part}"* ]] || { echo "${name}: no '${part}'"; false; }
        done
        run ! grep -E '\{(name|what|source|main|ours)\}|None' <<<"${page}"
        [ "$(wc -c <<<"${page}")" -lt 25000 ]
        [ "$(python3 "${PAGES}" render --short "${name}" | tr -d '\n' | wc -m)" -le 100 ]
    done
}

@test "the license part names the main component first where the image is mainly other software, and only there" {
    while read -r name component license; do
        page=$(python3 "${PAGES}" render "${name}")
        main=$(grep -n '^The image is mainly ' <<<"${page}")
        [[ "${main}" == *"${component}"*"${license//_/ }"* ]] || { echo "${name}: ${main}"; false; }
        [ "${main%%:*}" -lt "$(grep -n '^What this repository adds, ' <<<"${page}" | cut -d: -f1)" ]
    done <<'LIST'
scorpio-all-in-one-runner Scorpio BSD_3-Clause_License
keycloak Keycloak Apache_License_2.0
debezium-postgresql-connector Debezium Apache_License_2.0
fuseki Fuseki Apache_License_2.0
flink-sql-gateway Flink Apache_License_2.0
flink-operator Flink Apache_License_2.0
LIST
    for name in kafka-bridge flink-services-operator kms-deployer; do
        page=$(python3 "${PAGES}" render "${name}")
        run ! grep 'The image is mainly' <<<"${page}"
        [[ "${page}" == *"What this repository provides, "* ]]
    done
}

@test "the source image's page says how to copy a package's source out" {
    page=$(python3 "${PAGES}" render digitaltwin-sources)
    [[ "${page}" == *'docker create ibn40/digitaltwin-sources:<tag> none'* ]]
    [[ "${page}" == *'kept as long as the images of the same tag'* ]]
    [[ "${page}" == *'**Documentation:** the [project manual](https://industryfusion.github.io/DigitalTwin/)'* ]]
    [[ "${page}" == *'a release candidate, `v<version>-rc<n>`'* ]]
}

@test "render and list need no network, and an unknown image is an error" {
    run -0 python3 "${PAGES}" list
    [ "${#lines[@]}" -eq 10 ]
    run -2 python3 "${PAGES}" render no-such-image
    [[ "${output}" == *"no-such-image is none of our images"* ]]
}

@test "publish sets the short and the full description of every image, and check agrees" {
    hub
    run -0 python3 "${PAGES}" publish --tag v1.0.0
    [[ "${output}" != *secret-token* ]]
    [ "$(sort -u changes | wc -l)" -eq 10 ]
    [ "$(jq -r '.fuseki.full_description' pages.json)" = "$(python3 "${PAGES}" render fuseki)" ]
    [ "$(jq -r '.fuseki.description' pages.json)" = "$(python3 "${PAGES}" render --short fuseki)" ]
    unset DOCKER_USERNAME DOCKER_PASSWORD
    run -0 python3 "${PAGES}" check
}

@test "no page is set before the source image it names is on Docker Hub" {
    hub NO_SOURCES
    run -1 python3 "${PAGES}" publish --tag v1.0.0
    [[ "${output}" == *"digitaltwin-sources:v1.0.0, which the pages name, is not on Docker Hub"* ]]
    [ ! -e changes ]
}

@test "a release candidate sets the pages by hand" {
    hub
    run -0 python3 "${PAGES}" publish --tag v1.0.0-rc1
    [ "$(sort -u changes | wc -l)" -eq 10 ]
}

@test "a release candidate sets no page before its source image is on Docker Hub" {
    hub NO_SOURCES
    run -1 python3 "${PAGES}" publish --tag v1.0.0-rc1
    [[ "${output}" == *"digitaltwin-sources:v1.0.0-rc1, which the pages name, is not on Docker Hub"* ]]
    [ ! -e changes ]
}

@test "only a release or a release candidate sets pages: no nightly, no other suffix" {
    hub
    for tag in nightly-2026-12-21 v1.0.0-beta latest v1.0.0-rc ''; do
        run -2 python3 "${PAGES}" publish --tag "${tag}"
    done
    [ ! -e changes ]
}

@test "a refused page is named, and the others are set" {
    hub REFUSE=keycloak
    run -1 python3 "${PAGES}" publish --tag v1.0.0
    [[ "${output}" == *"keycloak: not set (403)"* ]]
    [[ "${output}" == *"fuseki: as in images/hub"* ]]
}

@test "a page that Docker Hub kept differently is named" {
    hub TRUNCATE=fuseki
    run -1 python3 "${PAGES}" publish --tag v1.0.0
    [[ "${output}" == *"fuseki: its full description differs"* ]]
}

@test "check names a page that differs, without credentials, and can be asked for one image" {
    unset DOCKER_USERNAME DOCKER_PASSWORD
    hub
    run -1 python3 "${PAGES}" check kafka-bridge
    [ "${output}" = "kafka-bridge: its short description differs from the text in images/hub" ]
    [ ! -e changes ]
}

@test "probe says that the token may set a page, and leaves the page as it was" {
    hub
    curl -s -X PATCH -H 'Authorization: Bearer jwt' -d '{"description":"old","full_description":"written by hand\n"}' \
        "${DOCKER_HUB_API}/v2/repositories/ibn40/fuseki/" > /dev/null
    rm changes
    run -0 python3 "${PAGES}" probe fuseki
    [ "${output}" = "fuseki: this token may set the page; it is as before" ]
    [ "$(cat changes)" = fuseki ]
    [ "$(jq -c .fuseki pages.json)" = '{"description":"old","full_description":"written by hand\n"}' ]
    # and a page without any text
    run -0 python3 "${PAGES}" probe keycloak
}

@test "probe says when the page did not stay as it was" {
    hub ALTER=fuseki
    run -1 python3 "${PAGES}" probe fuseki
    [[ "${output}" == *"fuseki: the token may set the page, but the page is not as before"* ]]
}

@test "probe says when the token may not set the page" {
    hub REFUSE=fuseki
    run -1 python3 "${PAGES}" probe fuseki
    [[ "${output}" == *"fuseki: this token may not set the page (403)"* ]]
    [[ "${output}" != *secret-token* ]]
    run -2 python3 "${PAGES}" probe no-such-image
}

@test "a release sets the pages, a run by hand only when asked to" {
    run -0 python3 - "${ROOT}/.github/workflows" <<'PY'
import sys
import yaml
pages = yaml.safe_load(open(sys.argv[1] + '/docker-hub-pages.yaml'))
on = pages[True]                # YAML reads the key `on` as true
assert set(on) == {'workflow_call', 'workflow_dispatch'}
assert on['workflow_dispatch']['inputs']['publish']['default'] is False
step = pages['jobs']['pages']['steps'][-1]
assert step['if'] == '${{ inputs.publish && !inputs.probe }}' and 'publish --tag' in step['run']
job = yaml.safe_load(open(sys.argv[1] + '/release.yaml'))['jobs']['docker-hub-pages']
assert job['uses'].endswith('/docker-hub-pages.yaml') and job['with']['publish'] is True
assert "contains(github.ref_name, '-')" in job['if'] and job['needs'] == 'push-release-images'
PY
}
