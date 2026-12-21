#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Who reaches Flink's pods (#1607, helm/charts/flink/README.md), as the chart
# renders it, and the labels of the components that need it.

# shellcheck disable=SC2016  # yq and jq expressions
ROOT="${BATS_TEST_DIRNAME}/../.."
CHART="${ROOT}/helm/charts/flink"

setup() {
    # the platform's own networkPolicy values; the rest only lets the chart render
    VALUES="${BATS_TEST_TMPDIR}/values.yaml"
    {
        printf '%s\n' 'mainRegistry: r' 'mainRepo: r' 'mainVersion: v0' 'externalRegistry: r' 'pullSecretCredentials: p' \
            'objectStore: {enabled: false, healthPath: /}' 'kafka: {bootstrapServer: "k:9092"}' \
            's3: {endpoint: s3, pathStyle: true, protocol: http, userAccessKey: a, userSecretKey: b}' \
            'alertForwarding: {quietMilliseconds: 1, maximumWaitMilliseconds: 1, lookBackMilliseconds: 1}' 'flink:' \
            '  {bucket: b, checkpointDir: c, haDir: h, savepointDir: s, jobmanagerCacheSize: 1, sqlClientPort: 9000, stateBackend: rocksdb, validationParallelism: 1,' \
            '   taskmanager: {cpu: 1, cpuLimitFactor: 1, memory: 1g, managedMemory: 1g, slots: 1}}'
    } > "${VALUES}"
    POLICY="${BATS_TEST_TMPDIR}/policy.yaml"
    { echo 'flink:'; sed -n '/^flink:$/,/^[a-zA-Z]*:$/p' "${ROOT}/helm/values.yaml.gotmpl" | sed -n '/^  networkPolicy:$/,/^  [^ ]/p' | sed '1!{/^  [^ ]/d}'; } > "${POLICY}"
}

render() {  # render <template> [helm args]
    local template=$1
    shift
    helm template flink "${CHART}" -n iff -f "${VALUES}" -f "${POLICY}" -s "templates/${template}" "$@" | yq -o json | jq -s 'map(select(. != null))'
}

@test "every service of Flink is cluster-internal" {
    services=$(render flink-services.yaml | jq '[.[] | select(.kind == "Service")]')
    [ "$(jq length <<<"${services}")" -eq 3 ]
    [ "$(jq -r '[.[].spec.type] | unique | join(",")' <<<"${services}")" = ClusterIP ]
}

@test "the policy selects Flink's pods and admits them to each other on every port" {
    spec=$(render networkpolicy.yaml | jq '.[0].spec')
    [ "$(jq -c .podSelector.matchLabels <<<"${spec}")" = '{"app":"flink-deployment"}' ]
    [ "$(jq -c .policyTypes <<<"${spec}")" = '["Ingress"]' ]
    [ "$(jq -c '[.ingress[] | select(has("ports") | not) | .from[]]' <<<"${spec}")" = '[{"podSelector":{"matchLabels":{"app":"flink-deployment"}}}]' ]
}

@test "the SQL gateway admits only the Flink services operator" {
    from=$(render networkpolicy.yaml | jq -c '[.[0].spec.ingress[] | select(any(.ports[]?; .port == 9000)) | .from[]]')
    [ "${from}" = '[{"podSelector":{"matchLabels":{"flink-access":"submit"}}}]' ]
    [ "$(render services-operator.yaml | jq -r '.[] | select(.kind == "Deployment") | .spec.template.metadata.labels["flink-access"]')" = submit ]
}

@test "the REST service admits the operators, the labelled components and the listed clients" {
    from=$(render networkpolicy.yaml | jq -c '[.[0].spec.ingress[] | select(any(.ports[]?; .port == 8081)) | .from[]]')
    [ "$(jq length <<<"${from}")" -eq 3 ]
    jq -e 'any(.[]; .podSelector.matchLabels["app.kubernetes.io/name"]? == "flink-kubernetes-operator")' <<<"${from}"
    jq -e 'any(.[]; .podSelector.matchExpressions? == [{"key":"flink-access","operator":"In","values":["rest","submit"]}])' <<<"${from}"
    jq -e 'any(.[]; .namespaceSelector.matchLabels["kubernetes.io/metadata.name"]? == "xana-pdt"
                    and .podSelector.matchLabels == {"app.kubernetes.io/component":"backend"})' <<<"${from}"
}

@test "the policy can be turned off" {
    run helm template flink "${CHART}" -n iff -f "${VALUES}" -f "${POLICY}" --set flink.networkPolicy.enabled=false
    [ "${status}" -eq 0 ]
    [[ "${output}" == *"name: flink-sql-gateway"* ]]
    [[ "${output}" != *"kind: NetworkPolicy"* ]]
}

@test "the watchdog, the connect-restarter and the KMS deployer carry the label" {
    for f in alerta/templates/platform-watchdog.yaml kafka/templates/connect-restarter.yaml kms-deployer/templates/_helpers.tpl; do
        [ "$(grep -c '^ *flink-access: rest$' "${ROOT}/helm/charts/${f}")" -eq 1 ] || { echo "${f}"; false; }
    done
}
