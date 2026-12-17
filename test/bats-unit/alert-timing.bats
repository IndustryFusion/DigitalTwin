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
# The timing of the alerts (openspec contracts/alert-forwarding and
# shacl2flink/validation-state): the validation's mini-batch latency and the
# two limits of Core Services are values of the chart, and a quiet time below
# four times the latency is named. The render tests need helmfile 0.149
# (RENDER_HELMFILE, helm/helmfile or on the PATH) and helm.

HELM_DIR="${BATS_TEST_DIRNAME}/../../helm"

helmfile_bin() {
    local candidate
    for candidate in "${RENDER_HELMFILE:-}" "${HELM_DIR}/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

# Skips the test without helmfile 0.x or helm; called in the test itself, as
# skip ends only the shell it runs in.
require_render() {
    HELMFILE_BIN=$(helmfile_bin) || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    command -v helm >/dev/null || skip "no helm"
}

# render <release> [helmfile option]...: the manifests of a release of helmfile.yaml
# in ${BATS_TEST_TMPDIR}/out, what helmfile says in ${BATS_TEST_TMPDIR}/said
render() {
    local release=$1
    shift
    (cd "${HELM_DIR}" && "${HELMFILE_BIN}" "$@" -f helmfile.yaml -l app="${release}" template) \
        > "${BATS_TEST_TMPDIR}/out" 2> "${BATS_TEST_TMPDIR}/said"
}

jobmanager_env() {  # jobmanager_env <name>
    yq "select(.kind == \"FlinkDeployment\") | .. | select(has(\"env\")) | .env[] | select(.name == \"$1\") | .value" \
        < "${BATS_TEST_TMPDIR}/out"
}

@test "the defaults: 0.5 s of quiet, at most 10 s, and no warning" {
    require_render
    render flink
    [ "$(jobmanager_env ALERT_QUIET_MILLISECONDS)" = 500 ]
    [ "$(jobmanager_env ALERT_MAXIMUM_WAIT_MILLISECONDS)" = 10000 ]
    [ "$(jobmanager_env ALERT_LOOK_BACK_MILLISECONDS)" = 600000 ]
    if grep -q WARNING "${BATS_TEST_TMPDIR}/said"; then cat "${BATS_TEST_TMPDIR}/said"; false; fi
}

@test "an environment sets both limits" {
    require_render
    render flink --state-values-set alertForwarding.quietMilliseconds=2000 \
        --state-values-set alertForwarding.maximumWaitMilliseconds=20000
    [ "$(jobmanager_env ALERT_QUIET_MILLISECONDS)" = 2000 ]
    [ "$(jobmanager_env ALERT_MAXIMUM_WAIT_MILLISECONDS)" = 20000 ]
}

@test "a quiet time below four times the latency is named and rendered, not among the manifests" {
    require_render
    render flink --state-values-set alertForwarding.quietMilliseconds=300
    grep -q "WARNING: alertForwarding.quietMilliseconds is 300, .*flink.miniBatchLatencyMilliseconds (100)" \
        "${BATS_TEST_TMPDIR}/said"
    [ "$(jobmanager_env ALERT_QUIET_MILLISECONDS)" = 300 ]
    if grep -q WARNING "${BATS_TEST_TMPDIR}/out"; then false; fi
}

@test "the retention of iff.alerts.bulk is longer than the look-back of Core Services" {
    require_render
    bulk_retention() {
        yq 'select(.kind == "KafkaTopic" and .metadata.name == "iff.alerts.bulk") | .spec.config["retention.ms"]' \
            < "${BATS_TEST_TMPDIR}/out"
    }
    render sql-core
    [ "$(bulk_retention)" = 900000 ]
    # it follows a longer look-back, as a plain number
    render sql-core --state-values-set alertForwarding.lookBackMilliseconds=3600000
    [ "$(bulk_retention)" = 3900000 ]
}

@test "the check names only what is too short, and never fails" {
    local said
    said=$(bash "${HELM_DIR}/check-alert-timing.sh" 250 999)
    [[ "${said}" == *"is 999"*"(250)"*"at least 1000"* ]]
    [ -z "$(bash "${HELM_DIR}/check-alert-timing.sh" 250 1000)" ]
    [ -z "$(bash "${HELM_DIR}/check-alert-timing.sh" 500 2000)" ]
    [ -z "$(bash "${HELM_DIR}/check-alert-timing.sh" x "")" ]
}

@test "both helmfiles run the check, with the defaults of the chart's values" {
    local latency quiet helmfile
    latency=$(sed -n 's/.*get "flink.miniBatchLatencyMilliseconds" \([0-9]*\) .*/\1/p' "${HELM_DIR}/values.yaml.gotmpl")
    quiet=$(sed -n 's/.*get "alertForwarding.quietMilliseconds" \([0-9]*\) .*/\1/p' "${HELM_DIR}/values.yaml.gotmpl")
    [ "${latency}" = 100 ]
    [ "${quiet}" = 500 ]
    for helmfile in helmfile.yaml helmfile-shacl.yaml; do
        grep -F './check-alert-timing.sh' "${HELM_DIR}/${helmfile}" \
            | grep -F "\"flink.miniBatchLatencyMilliseconds\" ${latency} " \
            | grep -qF "\"alertForwarding.quietMilliseconds\" ${quiet} " || { echo "${helmfile}"; false; }
    done
}
