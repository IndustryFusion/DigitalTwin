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
# How the deploy scripts reach Alerta, Flink REST and Fuseki
# (openspec gh-1328-kms-deployer): in a pod of the cluster (the KMS deployer
# Job) at their service addresses, so that the Job needs no port-forward
# right; elsewhere through a port-forward, as before. kubectl and curl are
# stubs that log their calls.

# shellcheck disable=SC2030,SC2031  # per-test env is intentionally test-local

bats_require_minimum_version 1.5.0

DIR="${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink"

setup() {
    WORK="$(mktemp -d)"
    export WORK CALLS="${WORK}/calls.log"
    mkdir -p "${WORK}/bin"
    : > "${CALLS}"
    cat > "${WORK}/bin/kubectl" <<'EOF'
#!/bin/bash
echo "kubectl $*" >> "${CALLS}"
case "$*" in
    *port-forward*) exec sleep 30 3>&- ;;
esac
EOF
    cat > "${WORK}/bin/curl" <<'EOF'
#!/bin/bash
url=""
out=/dev/stdout
for a in "$@"; do case "$a" in http*) url=$a ;; esac; done
prev=""
for a in "$@"; do [ "$prev" = -o ] && out=$a; prev=$a; done
echo "curl ${url}" >> "${CALLS}"
# A pod the NetworkPolicy does not admit yet: the first pings get no answer.
if [[ "${url}" == *'/$/ping' ]] && [ -n "${PING_FAILS:-}" ]; then
    n=$(grep -c '/\$/ping$' "${CALLS}")
    [ "${n}" -gt "${PING_FAILS}" ] || exit 7
fi
case "${url}" in
    */query) printf '{"results":{"bindings":[{"n":{"value":"3"}}]}}' ;;
    *) [ "${out}" = /dev/null ] || : ; [[ " $* " == *" -w "* ]] && printf 200 ;;
esac
exit 0
EOF
    chmod +x "${WORK}/bin/"*
    export PATH="${WORK}/bin:${PATH}"
    printf '@prefix ex: <https://e/> .\nex:a ex:b ex:c .\n' > "${WORK}/shacl.ttl"
    cp "${WORK}/shacl.ttl" "${WORK}/knowledge.ttl"
    unset KUBERNETES_SERVICE_HOST SERVICE_ACCESS
}

teardown() {
    pkill -f "sleep 30" 2>/dev/null || true
    rm -rf "${WORK}"
}

@test "fuseki_kms.sh in a pod: the service address, no port-forward" {
    export KUBERNETES_SERVICE_HOST=10.43.0.1
    run bash "${DIR}/fuseki_kms.sh" deploy iff iff http://fuseki.local/iff "${WORK}/shacl.ttl" "${WORK}/knowledge.ttl"
    echo "${output}"
    cat "${CALLS}"
    [ "$status" -eq 0 ]
    run ! grep -q port-forward "${CALLS}"
    grep -q "^curl http://fuseki.iff.svc:3031/iff/data?graph=http://fuseki.local/iff/shacl.ttl" "${CALLS}"
}

@test "fuseki_kms.sh in a pod waits until Fuseki answers: a new pod's first seconds" {
    export KUBERNETES_SERVICE_HOST=10.43.0.1 PING_FAILS=2
    run bash "${DIR}/fuseki_kms.sh" deploy iff iff http://fuseki.local/iff "${WORK}/shacl.ttl" "${WORK}/knowledge.ttl"
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(grep -c '/\$/ping$' "${CALLS}")" -ge 3 ]
    grep -q "^curl http://fuseki.iff.svc:3031/iff/data?graph=http://fuseki.local/iff/shacl.ttl" "${CALLS}"
}

@test "fuseki_kms.sh in a pod gives up when Fuseki never answers" {
    export KUBERNETES_SERVICE_HOST=10.43.0.1 PING_FAILS=1000 FUSEKI_WAIT=2
    run bash "${DIR}/fuseki_kms.sh" deploy iff iff http://fuseki.local/iff "${WORK}/shacl.ttl" "${WORK}/knowledge.ttl"
    [ "$status" -eq 1 ]
    [[ "${output}" == *"Fuseki did not answer at http://fuseki.iff.svc:3031"* ]]
    run ! grep -q "/iff/data" "${CALLS}"
}

@test "fuseki_kms.sh outside the cluster: a port-forward, as before" {
    run bash "${DIR}/fuseki_kms.sh" undeploy iff iff http://fuseki.local/iff
    echo "${output}"
    [ "$status" -eq 0 ]
    grep -q "^kubectl -n iff port-forward svc/fuseki" "${CALLS}"
    grep -q "^curl http://127.0.0.1:" "${CALLS}"
}

@test "fuseki_kms.sh: SERVICE_ACCESS=forward in a pod still forwards" {
    export KUBERNETES_SERVICE_HOST=10.43.0.1 SERVICE_ACCESS=forward
    run bash "${DIR}/fuseki_kms.sh" undeploy iff iff http://fuseki.local/iff
    [ "$status" -eq 0 ]
    grep -q port-forward "${CALLS}"
}

base_url_of() {
    bash -c '
        NAMESPACE=iff STATEMENTSET=s POLL=0.1 KUBECTL_TIMEOUT=5 CONNECT_TIMEOUT=2
        fail() { echo "fail: $*"; exit 1; }
        . "$1/validation_job.sh"
        base_url "$2"' _ "${DIR}" "$1"
}

@test "validation_job.sh in a pod: Alerta and Flink at their service addresses" {
    export KUBERNETES_SERVICE_HOST=10.43.0.1
    run base_url_of alerta
    [ "$status" -eq 0 ]
    [ "${output}" = "http://alerta.iff.svc:8080" ]
    run base_url_of flink
    [ "${output}" = "http://flink-jobmanager-rest.iff.svc:8081" ]
    run ! grep -q port-forward "${CALLS}"
}

@test "validation_job.sh outside the cluster: a port-forward, as before" {
    run base_url_of flink
    echo "${output}"
    [ "$status" -eq 0 ]
    [[ "${output}" == http://127.0.0.1:* ]]
    grep -q "port-forward svc/flink-jobmanager-rest" "${CALLS}"
}

@test "an unknown SERVICE_ACCESS is refused" {
    export SERVICE_ACCESS=sometimes
    run bash "${DIR}/fuseki_kms.sh" undeploy iff iff http://fuseki.local/iff
    [ "$status" -eq 2 ]
    [[ "${output}" == *"SERVICE_ACCESS must be direct or forward"* ]]
}
