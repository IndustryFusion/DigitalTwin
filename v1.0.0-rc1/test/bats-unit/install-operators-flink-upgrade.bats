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
# The upgrade of the Flink operator, whose image holds Core Services (#1533):
# install_operators.sh flink brings an existing operator to DOCKER_TAG, online
# and offline, installs no other operator, and restarts Core Services with a
# new restart nonce, so that its job runs the jar of the new image.

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."

setup() {
    T="${BATS_TEST_TMPDIR}/tree"
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${T}/helm/airgap-deployment/flink-kubernetes-operator" "${BIN}"
    cp "${REPO}/helm/install_operators.sh" "${REPO}/helm/env.sh" "${T}/helm/"
    touch "${T}/.env" "${T}/helm/common.yaml" "${T}/helm/flink-operator-values.yaml"
    : > "${LOG}"
    for cmd in wget yq helm sleep; do
        printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "${cmd}" "${LOG}" > "${BIN}/${cmd}"
    done
    # git: a clone makes the repository's folder
    cat > "${BIN}/git" <<STUB
#!/bin/sh
echo "git \$*" >> "${LOG}"
if [ "\$1" = clone ]; then
    for last; do :; done
    mkdir -p "\$(basename "\${last}" .git)"
fi
STUB
    # kubectl: the webhook answers; Core Services has the job abc and the
    # nonce 4, or isn't there with CORE_MISSING=1
    cat > "${BIN}/kubectl" <<STUB
#!/bin/sh
echo "kubectl \$*" >> "${LOG}"
case "\$*" in
    *--dry-run=server*) cat > /dev/null; echo "flinkdeployment.flink.apache.org/webhook-probe created (server dry run)" ;;
    *"get flinksessionjob core-services-job"*)
        [ -n "\${CORE_MISSING:-}" ] && { echo 'Error from server (NotFound): flinksessionjobs "core-services-job" not found' >&2; exit 1; }
        case "\$*" in *jobId*) echo abc ;; *restartNonce*) echo 4 ;; esac ;;
esac
STUB
    chmod +x "${BIN}"/*
}

install_operators() {  # install_operators [part]
    run env PATH="${BIN}:${PATH}" OFFLINE="${OFFLINE:-false}" DOCKER_TAG=v1.2 CORE_MISSING="${CORE_MISSING:-}" \
        bash -c "cd '${T}/helm' && bash install_operators.sh $*"
}

@test "install_operators.sh flink brings the existing operator to DOCKER_TAG and installs no other operator" {
    install_operators flink
    echo "${output}"
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"The Flink operator runs v1.2"* ]]
    grep -q "^helm -n iff upgrade --install flink-kubernetes-operator flink-kubernetes-operator/flink-kubernetes-operator .*--set image.tag=v1.2" "${LOG}"
    grep -q "rollout status deployment/flink-kubernetes-operator" "${LOG}"
    # no other operator: helm runs for the Flink operator alone, and Keycloak's step is skipped
    run ! grep -qE '^helm .*(strimzi|emqx|cert-manager|postgres-operator|reloader|velero)' "${LOG}"
    run ! grep -q keycloak "${LOG}"
}

@test "offline too, install_operators.sh flink upgrades the operator from the air-gap chart" {
    OFFLINE=true install_operators flink
    [ "${status}" -eq 0 ]
    grep -q "^helm -n iff upgrade --install flink-kubernetes-operator flink-kubernetes-operator-1.14.0-helm.tgz .*--set image.tag=v1.2" "${LOG}"
}

@test "afterwards Core Services restarts with the next nonce, so that its job runs the new image's jar" {
    install_operators flink
    [ "${status}" -eq 0 ]
    grep -q 'kubectl -n iff patch flinksessionjob core-services-job --type merge -p {"spec":{"restartNonce":5}}' "${LOG}"
    # the restart after the operator answers
    [ "$(grep -n -- '--dry-run=server' "${LOG}" | tail -1 | cut -d: -f1)" -lt "$(grep -n 'patch flinksessionjob' "${LOG}" | cut -d: -f1)" ]
    [[ "${output}" == *"Core Services (job abc) restarts from the jar of the new operator image"* ]]
}

@test "a platform without Core Services yet gets no restart" {
    CORE_MISSING=1 install_operators flink
    [ "${status}" -eq 0 ]
    run ! grep -q 'patch flinksessionjob' "${LOG}"
}

# helmfile.yaml takes Velero's chart from the checkout: an upgrade from a fresh checkout needs it (#1438)
@test "install_operators.sh velero fetches Velero's chart at its version and applies its CRDs, and nothing else" {
    install_operators velero
    [ "${status}" -eq 0 ]
    grep -q "^git clone https://github.com/vmware-tanzu/helm-charts.git" "${LOG}"
    grep -q "^git checkout velero-" "${LOG}"
    grep -q "^kubectl -n velero apply -f ./charts/velero/crds/" "${LOG}"
    run ! grep -qE '^helm|flinksessionjob|keycloak' "${LOG}"
}

@test "only keycloak, flink and velero can be installed alone" {
    install_operators strimzi
    [ "${status}" -eq 2 ]
    [[ "${output}" == *"Usage: install_operators.sh [keycloak|flink|velero]"* ]]
}
