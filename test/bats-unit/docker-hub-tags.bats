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
# Which Docker Hub tags go (#1527), and that the deletion takes exactly the
# list a person has seen: against recorded pages and a stand-in for Docker Hub
# on localhost that records every call.

# shellcheck disable=SC2030,SC2031  # bats runs each test in a subshell
bats_require_minimum_version 1.5.0

TOOL="${BATS_TEST_DIRNAME}/../../.github/scripts/docker_hub_tags.py"

setup() {
    cd "${BATS_TEST_TMPDIR}" || return 1
    printf 'v0.6.0\nv0.7.1\nv0.9\nv0.10\n' > releases
    export RELEASES="${PWD}/releases"
    cat > pages.json <<'JSON'
{"kafka-bridge": [{"results": [
  {"name": "nightly-2026-11-17", "tag_last_pushed": "2026-11-17T01:00:00Z"},
  {"name": "nightly-2026-11-18", "tag_last_pushed": "2026-11-18T01:00:00Z"},
  {"name": "v0.6.0", "tag_last_pushed": "2024-05-22T01:00:00Z"},
  {"name": "v0.7.1", "tag_last_pushed": "2025-07-11T01:00:00Z"},
  {"name": "v0.10-latest", "tag_last_pushed": "2026-11-09T01:00:00Z"},
  {"name": "v0.9", "tag_last_pushed": "2026-04-24T01:00:00Z"},
  {"name": "v3.0.11", "tag_last_pushed": "2023-06-16T01:00:00Z"},
  {"name": "latest", "tag_last_pushed": "2026-12-01T01:00:00Z"},
  {"name": "nightly", "tag_last_pushed": "2026-12-02T01:00:00Z"}]}]}
JSON
    for repository in flink-sql-gateway flink-services-operator debezium-postgresql-connector keycloak \
                      flink-operator fuseki kms-deployer scorpio-all-in-one-runner; do
        jq --arg r "${repository}" '.[$r] = [{"results": [{"name": "latest", "tag_last_pushed": "2026-01-01T00:00:00Z"}]}]' pages.json > p && mv p pages.json
    done
}

list() { python3 "${TOOL}" list --today 2026-12-18 --from pages.json; }

@test "only the nightlies of 30 days, v0.9, v0.10 and latest stay" {
    run -0 list
    echo "${output}"
    [[ "${output}" == *$'kafka-bridge\tnightly-2026-11-17\tgo\tnightly, 31 days old'* ]]
    [[ "${output}" == *$'kafka-bridge\tnightly-2026-11-18\tkeep\tnightly, 30 days old'* ]]
    [[ "${output}" == *$'kafka-bridge\tv0.6.0\tgo\trelease v0.6.0, pushed 2024-05-22'* ]]
    [[ "${output}" == *$'kafka-bridge\tv0.7.1\tgo\trelease v0.7.1, pushed 2025-07-11'* ]]
    [[ "${output}" == *$'kafka-bridge\tv0.9\tkeep\trelease v0.9 (kept), pushed 2026-04-24'* ]]
    [[ "${output}" == *$'kafka-bridge\tv0.10-latest\tkeep\trelease v0.10 (kept), pushed 2026-11-09'* ]]
    [[ "${output}" == *$'kafka-bridge\tv3.0.11\tother\tneither a nightly nor a release of this repository, pushed 2023-06-16'* ]]
    [[ "${output}" == *$'kafka-bridge\tlatest\tkeep\tlatest, pushed 2026-12-01'* ]]
    [[ "${output}" == *$'kafka-bridge\tnightly\tkeep\tnightly, pushed 2026-12-02'* ]]
    [[ "${output}" == *$'fuseki\tlatest\tkeep\tlatest, pushed 2026-01-01'* ]]
    [[ "${output}" == *"3 tags go, 1 others go only with --others, 13 stay"* ]]
}

@test "without the repository's releases nothing is judged" {
    : > releases
    run ! list
    [[ "${output}" == *"no release of the repository found"* ]]
}

@test "a repository without tags stops the list instead of judging less" {
    jq '.fuseki = []' pages.json > p && mv p pages.json
    run ! list
    [[ "${output}" == *"ibn40/fuseki lists no tag"* ]]
}

# hub: a stand-in for Docker Hub on a free port; LOGIN, PUSHED (tag=date,...);
# deleting nightly-2026-11-01 fails
hub() {
    cat > hub.py <<'PY'
import http.server, json, os, sys
pushed = dict(p.split('=') for p in os.environ.get('PUSHED', '').split(',') if p)
# EXPIRE: a token is refused after that many uses, as Docker Hub's ends after a while
expire, uses = int(os.environ.get('EXPIRE', 0)), {}
def refused(handler):
    token = handler.headers.get('Authorization', '')
    uses[token] = uses.get(token, 0) + 1
    return expire and uses[token] > expire
class Hub(http.server.BaseHTTPRequestHandler):
    def answer(self, status, body=b''):
        self.send_response(status); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
    def note(self): open('calls', 'a').write(f'{self.command} {self.path}\n')
    def do_POST(self):
        self.note(); n = sum(1 for _ in open('calls'))
        self.answer(int(os.environ.get('LOGIN', 200)), json.dumps({'token': f't{n}'}).encode())
    def do_GET(self):
        self.note()
        if refused(self): return self.answer(401)
        tag = self.path.rstrip('/').split('/')[-1]
        if tag == 'gone': return self.answer(404)
        self.answer(200, json.dumps({'tag_last_pushed': pushed.get(tag, '2024-01-01T00:00:00Z')}).encode())
    def do_DELETE(self):
        self.note()
        if refused(self): return self.answer(401)
        self.answer(500 if 'nightly-2026-11-01' in self.path else 204)
server = http.server.HTTPServer(('127.0.0.1', 0), Hub)
open('port', 'w').write(str(server.server_port)); server.serve_forever()
PY
    rm -f port calls
    python3 hub.py 3>&- &
    HUB_PID=$!
    for _ in $(seq 50); do [ -s port ] && break; sleep 0.1; done
    DOCKER_HUB_API="http://127.0.0.1:$(cat port)"
    export DOCKER_HUB_API DOCKER_USERNAME=u DOCKER_PASSWORD=p
}
teardown() { [ -z "${HUB_PID:-}" ] || kill "${HUB_PID}" 2> /dev/null || true; }

delete() { python3 "${TOOL}" delete --today 2026-12-18 --list listing.tsv; }

@test "releases from v0.9 on stay, with a suffix too, and older ones go" {
    printf 'v0.8.1\nv0.9\nv0.10\nv1.0.0-rc1\nv1.0.0\nv1.1.0\nv0.7.1\n' > releases
    jq '."kafka-bridge" = [{"results": [{"name": "v0.10-latest"}, {"name": "v0.9-debezium"}, {"name": "v0.8.1"}, {"name": "v0.7.1-x"},
                                        {"name": "v1.0.0-rc1"}, {"name": "v1.0.0"}, {"name": "v1.1.0"}]}]
        | ."digitaltwin-sources" = [{"results": [{"name": "v1.0.0-rc1"}, {"name": "v1.0.0"}, {"name": "v1.1.0"}]}]' pages.json > p && mv p pages.json
    run -0 list
    for tag in v0.10-latest v0.9-debezium v1.0.0-rc1 v1.0.0 v1.1.0; do
        [[ "${output}" == *$'kafka-bridge\t'"${tag}"$'\tkeep'* ]] || { echo "${tag}"; false; }
    done
    for tag in v1.0.0-rc1 v1.0.0 v1.1.0; do
        [[ "${output}" == *$'digitaltwin-sources\t'"${tag}"$'\tkeep'* ]] || { echo "${tag}"; false; }
    done
    [[ "${output}" == *$'v0.8.1\tgo\trelease v0.8.1,'* ]]
    [[ "${output}" == *$'v0.7.1-x\tgo\trelease v0.7.1,'* ]]
}

@test "the deletion takes the tags the list marks go, and nothing else" {
    printf 'kafka-bridge\tnightly-2026-11-17\tgo\tx\nkafka-bridge\tnightly-2026-12-17\tkeep\tx\nkafka-bridge\tv0.6.0\tgo\tx\n' > listing.tsv
    hub
    run -0 delete
    [[ "${output}" == *"2 tags deleted, 0 failed"* ]]
    [ "$(grep -c '^DELETE' calls)" -eq 2 ]
    grep -qx 'DELETE /v2/repositories/ibn40/kafka-bridge/tags/nightly-2026-11-17/' calls
    grep -qx 'DELETE /v2/repositories/ibn40/kafka-bridge/tags/v0.6.0/' calls
}

@test "a tag that would stay if judged today stays" {
    printf 'kafka-bridge\tnightly-2026-12-17\tgo\tx\n' > listing.tsv
    hub
    run -0 delete
    [[ "${output}" == *"kept: it would stay if judged today"* ]]
    run ! grep '^DELETE' calls
}

@test "a list that names another repository stops before it deletes there" {
    printf 'kafka-bridge\tnightly-2026-11-17\tgo\tx\nother-image\tnightly-2026-11-17\tgo\tx\n' > listing.tsv
    hub
    run ! delete
    [[ "${output}" == *"other-image is not one of our repositories"* ]]
    run ! grep 'other-image' calls
}

@test "a tag that is gone counts as done; one that can't be deleted fails the run" {
    printf 'kafka-bridge\tgone\tgo\tx\nkafka-bridge\tnightly-2026-11-01\tgo\tx\n' > listing.tsv
    printf 'kafka-bridge\tnightly-2026-11-02\tgo\tx\n' >> listing.tsv
    hub
    run -1 delete
    [[ "${output}" == *$'gone\twas not there'* ]]
    [[ "${output}" == *"1 tags deleted, 1 failed"* ]]
}

@test "the weekly run deletes nightlies, never a release" {
    printf 'kafka-bridge\tnightly-2026-11-17\tgo\tx\nkafka-bridge\tv0.6.0\tgo\tx\n' > listing.tsv
    hub
    run -0 python3 "${TOOL}" delete --nightlies-only --today 2026-12-18 --list listing.tsv
    [ "$(grep -c '^DELETE' calls)" -eq 1 ]
    run ! grep 'v0.6.0' calls
}

@test "the workflow deletes releases only by hand, with a list, and every week nightlies only" {
    run -0 python3 - "${BATS_TEST_DIRNAME}/../../.github/workflows/docker-hub-tags.yaml" <<'PY'
import sys, yaml
flow = yaml.safe_load(open(sys.argv[1]))
jobs = flow['jobs']
assert set(flow[True]) == {'schedule', 'workflow_dispatch'}, flow[True]
assert "workflow_dispatch" in jobs['delete']['if'] and 'inputs.delete' in jobs['delete']['if']
assert '--others' not in ' '.join(s.get('run', '') for s in jobs['weekly']['steps'])
assert 'inputs.list_run' in str(jobs['delete'])
weekly = ' '.join(s.get('run', '') for s in jobs['weekly']['steps'])
assert '--nightlies-only' in weekly and "schedule" in jobs['weekly']['if']
PY
}

@test "tags marked other are deleted only with --others, and then only those" {
    printf 'kafka-bridge\tnightly-2026-11-17\tgo\tx\nkafka-bridge\ttest-0.7.0\tother\tx\n' > listing.tsv
    PUSHED=test-0.7.0=2024-01-01T00:00:00Z hub
    run -0 delete
    run ! grep 'test-0.7.0' calls
    rm calls
    run -0 python3 "${TOOL}" delete --others --today 2026-12-18 --list listing.tsv
    [ "$(grep -c '^DELETE' calls)" -eq 1 ]
    grep -qx 'DELETE /v2/repositories/ibn40/kafka-bridge/tags/test-0.7.0/' calls
}

@test "latest and nightly stay, also when an old list marks them" {
    printf 'kafka-bridge\tlatest\tother\tx\nkafka-bridge\tnightly\tother\tx\n' > listing.tsv
    hub
    run -0 python3 "${TOOL}" delete --others --today 2026-12-18 --list listing.tsv
    run ! grep '^DELETE' calls
}

@test "an expired token: it logs in again and goes on" {
    for day in 01 02 03 04 05; do printf 'kafka-bridge\tnightly-2026-10-%s\tgo\tx\n' "${day}"; done > listing.tsv
    EXPIRE=3 hub
    run -0 delete
    echo "${output}"
    [[ "${output}" == *"5 tags deleted, 0 failed"* ]]
    [ "$(grep -c '^POST' calls)" -ge 3 ]
}

@test "a refused login deletes nothing" {
    printf 'kafka-bridge\tnightly-2026-11-17\tgo\tx\n' > listing.tsv
    LOGIN=401 hub
    run ! delete
    [[ "${output}" == *"refused the login (401)"* ]]
    run ! grep -E '^(GET|DELETE)' calls
}

@test "a nightly's source image goes with its images, after them; before the first one nothing is wrong" {
    run -0 list
    [[ "${output}" != *digitaltwin-sources* ]]
    jq '.["digitaltwin-sources"] = [{"results": [
        {"name": "nightly-2026-11-17", "tag_last_pushed": "2026-11-17T03:00:00Z"},
        {"name": "nightly-2026-11-18", "tag_last_pushed": "2026-11-18T03:00:00Z"}]}]' pages.json > p && mv p pages.json
    run -0 list
    [[ "${output}" == *$'digitaltwin-sources\tnightly-2026-11-17\tgo\tnightly, 31 days old'* ]]
    [[ "${output}" == *$'digitaltwin-sources\tnightly-2026-11-18\tkeep\tnightly, 30 days old'* ]]
    [ "$(grep $'\tnightly-2026-11-17\t' <<< "${output}" | tail -1 | cut -f1)" = digitaltwin-sources ]
}

@test "delete-latest lists latest of the nine images and deletes nothing with --dry-run" {
    hub
    run -0 python3 "${TOOL}" delete-latest --dry-run
    [ "$(grep -c $'\tlatest\twould be deleted\t' <<<"${output}")" -eq 9 ]
    [[ "${output}" != *digitaltwin-sources* ]]
    run ! grep -q '^DELETE' calls
}

@test "delete-latest deletes latest of the nine images and nothing else" {
    hub
    run -0 python3 "${TOOL}" delete-latest
    [[ "${output}" == *$'kafka-bridge\tlatest\tdeleted\t'* ]]
    [[ "${output}" == *"9 tags deleted, 0 failed"* ]]
    [ "$(grep -c '^DELETE' calls)" -eq 9 ]
    [ "$(grep '^DELETE' calls | grep -c '/tags/latest/$')" -eq 9 ]
    run ! grep -q 'digitaltwin-sources' calls
}

@test "delete-latest refuses once a release from 1.0 on exists" {
    hub
    printf 'v0.9\nv0.10\nv1.0.0-rc1\nv1.0.0\n' > releases
    run ! python3 "${TOOL}" delete-latest
    [[ "${output}" == *"v1.0.0 is a release, so latest is that release; nothing is deleted"* ]]
    [ ! -e calls ] || run ! grep -q '^DELETE' calls
}

@test "delete-latest takes a release candidate for no release" {
    hub
    printf 'v0.9\nv0.10\nv1.0.0-rc1\n' > releases
    run -0 python3 "${TOOL}" delete-latest --dry-run
}

@test "the workflow deletes latest only in a run of its own, never with delete or on the schedule" {
    python3 - "${BATS_TEST_DIRNAME}/../../.github/workflows/docker-hub-tags.yaml" <<'PY'
import sys, yaml
jobs = yaml.safe_load(open(sys.argv[1]))['jobs']
cond = jobs['latest']['if']
assert "workflow_dispatch" in cond and "inputs.latest" in cond and "!inputs.delete" in cond, cond
assert "!inputs.latest" in jobs['delete']['if'], jobs['delete']['if']
assert "!inputs.latest" in jobs['list']['if'], jobs['list']['if']
run = jobs['latest']['steps'][-2]['run']
assert 'delete-latest' in run and '--dry-run' in run, run
PY
}
