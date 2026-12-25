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
# Who reaches Kafka's listeners (#1651, helm/README.md "Kafka Access on
# Upgrade"), as the chart renders the Kafka resource: Strimzi turns the
# listeners' networkPolicyPeers into the NetworkPolicy it generates.

# shellcheck disable=SC2016  # yq and jq expressions
ROOT="${BATS_TEST_DIRNAME}/../.."

setup() {
    # the Kafka resource alone: the other templates need values it doesn't
    CHART="${BATS_TEST_TMPDIR}/chart"
    mkdir -p "${CHART}/templates"
    cp "${ROOT}/helm/charts/kafka/Chart.yaml" "${CHART}/"
    cp "${ROOT}/helm/charts/kafka/templates/KafkaCluster.yaml" "${ROOT}/helm/charts/kafka/templates/_helpers.tpl" "${CHART}/templates/"
    VALUES="${BATS_TEST_TMPDIR}/values.yaml"
    printf '%s\n' 'externalRegistry: r' 'kafka:' '  name: my-cluster' '  config: {logRetentionHours: 1}' \
        '  storage: {type: persistent-claim, size: 1Gi}' > "${VALUES}"
    # the platform's own networkPolicy values, as helm/values.yaml.gotmpl sets them
    sed -n '/^kafka:$/,/^[a-zA-Z]*:$/p' "${ROOT}/helm/values.yaml.gotmpl" | sed -n '/^  networkPolicy:$/,/^  [^ ]/p' | sed '1!{/^  [^ ]/d}' >> "${VALUES}"
}

listeners() {  # listeners [helm args]: the listeners of the Kafka resource, as JSON
    helm template k "${CHART}" -n iff -f "${VALUES}" "$@" | yq -o json | jq -s '[.[] | select(.kind == "Kafka")][0].spec.kafka.listeners'
}

@test "the platform's values restrict the listeners" {
    grep -q '^  networkPolicy:$' "${VALUES}"
    [ "$(yq '.kafka.networkPolicy.enabled' < "${VALUES}")" = true ]
}

@test "both listeners admit every pod of the platform's namespace" {
    run listeners
    [ "${status}" -eq 0 ]
    [ "$(jq -r '[.[].name] | join(",")' <<<"${output}")" = plain,tls ]
    for name in plain tls; do
        jq -e --arg n "${name}" '.[] | select(.name == $n) | .networkPolicyPeers
            | any(.[]; .namespaceSelector.matchLabels == {"kubernetes.io/metadata.name":"iff"} and (has("podSelector") | not))' <<<"${output}"
    done
}

@test "both listeners admit XANA's backend and no other pod of its namespace" {
    run listeners
    for name in plain tls; do
        peers=$(jq -c --arg n "${name}" '[.[] | select(.name == $n) | .networkPolicyPeers[]
            | select(.namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "xana-pdt")]' <<<"${output}")
        [ "${peers}" = '[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"xana-pdt"}},"podSelector":{"matchLabels":{"app.kubernetes.io/component":"backend"}}}]' ] \
            || { echo "${name}: ${peers}"; false; }
    done
}

@test "the listeners admit nobody else" {
    run listeners
    [ "$(jq '[.[].networkPolicyPeers | length] | unique' <<<"${output}")" = '[
  2
]' ]
}

@test "the platform's namespace is the release's" {
    run listeners
    jq -e '.[0].networkPolicyPeers[0].namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "iff"' <<<"${output}"
    output=$(helm template k "${CHART}" -n platform -f "${VALUES}" | yq -o json | jq -s '[.[] | select(.kind == "Kafka")][0].spec.kafka.listeners')
    jq -e 'all(.[]; .networkPolicyPeers[0].namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "platform")' <<<"${output}"
}

@test "a client of one's own is added to both listeners" {
    printf '%s\n' 'kafka:' '  networkPolicy:' '    clients:' '      - namespace: tools' \
        '        podSelector: {matchLabels: {app: reader}}' > "${BATS_TEST_TMPDIR}/own.yaml"
    run listeners -f "${BATS_TEST_TMPDIR}/own.yaml"
    [ "$(jq '[.[].networkPolicyPeers | length] | unique' <<<"${output}")" = '[
  2
]' ]
    jq -e 'all(.[]; any(.networkPolicyPeers[]; .namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "tools"
                                         and .podSelector.matchLabels == {"app":"reader"}))' <<<"${output}"
}

@test "the restriction can be turned off" {
    run listeners --set kafka.networkPolicy.enabled=false
    [ "${status}" -eq 0 ]
    [ "$(jq '[.[] | select(has("networkPolicyPeers"))] | length' <<<"${output}")" -eq 0 ]
}
