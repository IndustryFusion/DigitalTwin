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
# install_operators.sh reports success only when the Flink operator's webhook
# answers (#1413): the platform's flink release goes through it, and a webhook
# that doesn't answer yet failed the nightly's installation. It tries a
# server-side dry-run of a FlinkDeployment until the webhook answers, and when
# it never does, it prints the operator's pods, logs and events and fails.

bats_require_minimum_version 1.5.0

REPO="${BATS_TEST_DIRNAME}/../.."

setup() {
    T="${BATS_TEST_TMPDIR}/tree"
    BIN="${BATS_TEST_TMPDIR}/bin"
    LOG="${BATS_TEST_TMPDIR}/calls"
    mkdir -p "${T}/helm/airgap-deployment" "${T}/FlinkSqlServicesOperator/kubernetes" "${BIN}"
    cp "${REPO}/helm/install_operators.sh" "${REPO}/helm/env.sh" "${T}/helm/"
    touch "${T}/.env" "${T}/helm/common.yaml" "${T}/helm/flink-operator-values.yaml"
    for dir in postgres-operator emqx-operator Reloader flink-kubernetes-operator; do
        mkdir -p "${T}/helm/airgap-deployment/${dir}"
    done
    : > "${LOG}"
    for cmd in wget yq helm; do
        printf '#!/bin/sh\necho "%s $*" >> "%s"\n' "${cmd}" "${LOG}" > "${BIN}/${cmd}"
    done
    printf '#!/bin/sh\necho "sleep $*" >> "%s"\n' "${LOG}" > "${BIN}/sleep"
    cat > "${BIN}/git" <<EOF
#!/bin/sh
echo "git \$*" >> "${LOG}"
if [ "\$1" = clone ]; then
    for last; do :; done
    mkdir -p "\$(basename "\${last}" .git)"
fi
EOF
    # kubectl: a server-side dry-run fails as an unanswered webhook the first
    # \$WEBHOOK_FAILS times; WEBHOOK_ANSWER=deny makes the webhook answer with a
    # denial instead of an admission.
    cat > "${BIN}/kubectl" <<EOF
#!/bin/sh
echo "kubectl \$*" >> "${LOG}"
case "\$*" in
    *--dry-run=server*)
        cat > /dev/null
        n=\$(cat "${BATS_TEST_TMPDIR}/dryruns" 2>/dev/null || echo 0)
        n=\$((n + 1))
        echo "\$n" > "${BATS_TEST_TMPDIR}/dryruns"
        if [ "\$n" -le "\${WEBHOOK_FAILS:-0}" ]; then
            echo 'Error from server (InternalError): Internal error occurred: failed calling webhook "mutationwebhook.flink.apache.org": failed to call webhook: Post "https://flink-operator-webhook-service.iff.svc:443/mutate?timeout=10s": context deadline exceeded' >&2
            exit 1
        fi
        if [ "\${WEBHOOK_ANSWER:-admit}" = deny ]; then
            echo 'Error from server (Forbidden): admission webhook "validationwebhook.flink.apache.org" denied the request: Flink version must be defined' >&2
            exit 1
        fi
        echo "flinkdeployment.flink.apache.org/webhook-probe created (server dry run)" ;;
esac
EOF
    chmod +x "${BIN}"/*
}

install_operators() {
    run env PATH="${BIN}:${PATH}" OFFLINE="${OFFLINE:-false}" WEBHOOK_FAILS="${WEBHOOK_FAILS:-0}" \
        WEBHOOK_ANSWER="${WEBHOOK_ANSWER:-admit}" FLINK_WEBHOOK_ATTEMPTS="${FLINK_WEBHOOK_ATTEMPTS:-}" \
        bash -c "cd '${T}/helm' && bash install_operators.sh"
}

dryruns() {
    cat "${BATS_TEST_TMPDIR}/dryruns" 2>/dev/null || echo 0
}

@test "the installation waits for the Flink operator's rollout, then until its webhook answers" {
    WEBHOOK_FAILS=3 install_operators
    echo "${output}"
    [ "$status" -eq 0 ]
    [ "$(dryruns)" -eq 4 ]
    grep -q "kubectl -n iff rollout status deployment/flink-kubernetes-operator" "${LOG}"
    # the rollout before the first dry-run, and the success message after the last
    [ "$(grep -n 'rollout status deployment/flink-kubernetes-operator' "${LOG}" | head -1 | cut -d: -f1)" -lt \
      "$(grep -n -- '--dry-run=server' "${LOG}" | head -1 | cut -d: -f1)" ]
    [[ "${output}" == *"Operators installed successfully"* ]]
}

@test "a webhook that answers with a denial is answering" {
    WEBHOOK_ANSWER=deny install_operators
    [ "$status" -eq 0 ]
    [ "$(dryruns)" -eq 1 ]
}

@test "a webhook that never answers fails the installation and prints the operator's pods, logs and events" {
    WEBHOOK_FAILS=100 FLINK_WEBHOOK_ATTEMPTS=4 install_operators
    echo "${output}"
    [ "$status" -ne 0 ]
    [ "$(dryruns)" -eq 4 ]
    [[ "${output}" != *"Operators installed successfully"* ]]
    [[ "${output}" == *"failed calling webhook"* ]]
    grep -q "kubectl -n iff get pods -l app.kubernetes.io/name=flink-kubernetes-operator" "${LOG}"
    grep -q "kubectl -n iff logs -l app.kubernetes.io/name=flink-kubernetes-operator --all-containers" "${LOG}"
    grep -q "kubectl -n iff get events" "${LOG}"
}

@test "the offline installation waits for the webhook too" {
    OFFLINE=true WEBHOOK_FAILS=1 install_operators
    [ "$status" -eq 0 ]
    [ "$(dryruns)" -eq 2 ]
}
