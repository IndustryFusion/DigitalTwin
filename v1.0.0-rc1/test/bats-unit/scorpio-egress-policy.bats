#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Where the context broker may connect to (#1417, helm/charts/scorpio/README.md
# "Egress"), as the chart and every environment render it. The e2e test is
# test/bats/test-scorpio/test-scorpio-egress.bats.

ROOT="${BATS_TEST_DIRNAME}/../.."
CHART="${ROOT}/helm/charts/scorpio"

setup_file() {
    # The platform-wide values the chart's other templates need.
    cat > "${BATS_FILE_TMPDIR}/platform.yaml" <<'EOF'
clusterSvcName: acid-cluster
kafka: {name: my-cluster}
db: {dbUser: ngb, secretPostfix: credentials, scorpioDb: ngb}
keycloak:
  scorpio: {client: scorpio, realm: iff}
  externalAuthService: {protocol: "http:", domainname: keycloak.local, path: /auth}
scorpio: {externalHostname: ngsild.local, externalPath: /, heap_main: {Xms: -Xms64M, Xmx: -Xmx64M}, resources_main: {}}
ingressType: traefik
certmanager: {issuer: issuer, secret: secret}
mainRegistry: docker.io
mainRepo: ibn40
mainVersion: v0.0
EOF
}

# policy [helm args]: the rendered NetworkPolicy as JSON, empty when there is none
policy() {
    helm template scorpio "${CHART}" -n iff -f "${BATS_FILE_TMPDIR}/platform.yaml" "$@" \
        | yq -o json 'select(.kind == "NetworkPolicy")'
}

# rules <policy> <jq filter on a peer>: the rules with a peer matching the filter
rules() {
    jq -c "[.spec.egress[] | select(.to // [] | any($2))]" <<<"$1"
}

# ports <rules>: their TCP ports, sorted
ports() {
    jq -r '[.[].ports[]? | select(.protocol == "TCP").port] | sort | map(tostring) | join(" ")' <<<"$1"
}

# namespaces <rules>: the namespaces their peers name in a list
namespaces() {
    jq -r '[.[].to[].namespaceSelector.matchExpressions[]?.values[]] | join(" ")' <<<"$1"
}

# except <policy>: what the rule for outside the cluster leaves out
except() {
    jq -r '[.spec.egress[].to[].ipBlock | select(. != null and .cidr == "0.0.0.0/0")]
        | if length == 1 then .[0].except | join(" ") else "not one open rule" end' <<<"$1"
}

# notes [helm args]: what helm prints after an installation. Rendered as a
# value in a copy of the chart, since `helm template` leaves NOTES.txt out.
notes() {
    local copy="${BATS_TEST_TMPDIR}/chart"
    rm -rf "${copy}"
    cp -r "${CHART}" "${copy}"
    mv "${copy}/templates/NOTES.txt" "${copy}/notes.txt"
    printf 'kind: Notes\ntext: {{ tpl (.Files.Get "notes.txt") . | quote }}\n' > "${copy}/templates/notes.yaml"
    helm template scorpio "${copy}" -n iff -f "${BATS_FILE_TMPDIR}/platform.yaml" "$@" | yq 'select(.kind == "Notes") | .text'
}

@test "the policy is for the broker's pod, and for outgoing connections only" {
    p=$(policy)
    [ "$(jq -r .metadata.name <<<"${p}")" = scorpio-all-in-one-runner-egress ]
    [ "$(jq -r .metadata.namespace <<<"${p}")" = iff ]
    [ "$(jq -c .spec.policyTypes <<<"${p}")" = '["Egress"]' ]
    # every label it selects is one the broker's pod carries
    pod=$(helm template scorpio "${CHART}" -f "${BATS_FILE_TMPDIR}/platform.yaml" \
        --show-only templates/scorpio-aaio.yaml | yq -o json '.spec.template.metadata.labels')
    jq -e --argjson labels "${pod}" \
        '.spec.podSelector.matchLabels | length > 0 and (to_entries | all($labels[.key] == .value))' <<<"${p}"
}

@test "every rule names its targets and its ports, except the one for outside the cluster" {
    p=$(policy)
    [ "$(jq '[.spec.egress[] | select((.to // []) | length == 0)] | length' <<<"${p}")" = 0 ]
    [ "$(jq -r '[.spec.egress[] | select(.ports == null).to[].ipBlock.cidr] | join(" ")' <<<"${p}")" = 0.0.0.0/0 ]
    # an empty selector would match every pod or every namespace
    [ "$(jq '[.spec.egress[].to[] | .podSelector, .namespaceSelector | select(. == {})] | length' <<<"${p}")" = 0 ]
}

@test "name resolution is allowed in its namespace only" {
    r=$(jq -c '[.spec.egress[] | select(.ports // [] | any(.protocol == "UDP"))]' <<<"$(policy)")
    [ "$(jq length <<<"${r}")" = 1 ]
    [ "$(namespaces "${r}")" = kube-system ]
    [ "$(jq -c '[.[0].ports[] | "\(.protocol) \(.port)"]' <<<"${r}")" = '["UDP 53","TCP 53"]' ]
}

@test "the broker reaches its database, Kafka, the MQTT broker and Keycloak on their ports" {
    p=$(policy)
    db='{"application": "spilo", "cluster-name": "acid-cluster"}'
    kafka='{"strimzi.io/cluster": "my-cluster", "strimzi.io/kind": "Kafka"}'
    [ "$(ports "$(rules "${p}" ".podSelector.matchLabels == ${db}")")" = 5432 ]
    [ "$(ports "$(rules "${p}" ".podSelector.matchLabels == ${kafka}")")" = "9092 9093" ]
    [ "$(ports "$(rules "${p}" '.podSelector.matchLabels == {"apps.emqx.io/instance": "emqx"}')")" = "1883 8883" ]
    [ "$(ports "$(rules "${p}" '.podSelector.matchLabels == {"app": "keycloak"}')")" = "8080 8443" ]
}

@test "the broker reaches the ingress controller, for Keycloak's external URL, also on its pods' ports" {
    r=$(jq -c '[.spec.egress[] | select(.ports // [] | any(.port == 443))]' <<<"$(policy)")
    [ "$(jq length <<<"${r}")" = 1 ]
    [ "$(namespaces "${r}")" = "kube-system ingress-nginx" ]
    # traefik's pods listen on 8000 and 8443, and a policy sees the pod's port
    [ "$(ports "${r}")" = "80 443 8000 8443" ]
}

@test "the ingress controller's pods can be named, within its namespaces" {
    p=$(policy --set 'aaio.egressPolicy.ingressPodSelector.matchLabels.app\.kubernetes\.io/name=ingress-nginx')
    peer=$(jq -c '[.spec.egress[] | select(.ports // [] | any(.port == 443))][0].to[0]' <<<"${p}")
    [ "$(jq -c .podSelector <<<"${peer}")" = '{"matchLabels":{"app.kubernetes.io/name":"ingress-nginx"}}' ]
    # in one peer with the namespaces: a peer of its own would allow the pods of the broker's namespace
    [ "$(jq -r '.namespaceSelector.matchExpressions[0].values | join(" ")' <<<"${peer}")" = "kube-system ingress-nginx" ]
    [ "$(jq '[.spec.egress[] | select(.ports // [] | any(.port == 443))][0].to | length' <<<"${p}")" = 1 ]
}

@test "XANA's backend is a notification target by default, on its port only" {
    r=$(rules "$(policy)" '.namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "xana-pdt"')
    [ "$(jq -c '.[0].to | map(.podSelector.matchLabels)' <<<"${r}")" = '[{"app.kubernetes.io/component":"backend"}]' ]
    [ "$(ports "${r}")" = 8000 ]
}

# targets <yaml list>: a values file with these notification targets
targets() {
    echo "aaio: {egressPolicy: {notificationTargets: [$1]}}" > "${BATS_TEST_TMPDIR}/targets.yaml"
    echo "${BATS_TEST_TMPDIR}/targets.yaml"
}

@test "an installation's own notification target is a value" {
    p=$(policy -f "$(targets '{namespace: consumers, podSelector: {matchLabels: {app: receiver}}, ports: [8080]}')")
    r=$(rules "${p}" '.namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "consumers"')
    [ "$(jq -c '.[0].to[0].podSelector.matchLabels' <<<"${r}")" = '{"app":"receiver"}' ]
    [ "$(ports "${r}")" = 8080 ]
    # the list replaces the default one
    [ "$(rules "${p}" '.namespaceSelector.matchLabels["kubernetes.io/metadata.name"] == "xana-pdt"')" = "[]" ]
}

@test "a notification target without a namespace, a selector or ports is refused: it would open more than it names" {
    for target in '{podSelector: {matchLabels: {app: a}}, ports: [8080]}' '{namespace: consumers, ports: [8080]}' \
        '{namespace: consumers, podSelector: {}, ports: [8080]}' '{namespace: consumers, podSelector: {matchLabels: {app: a}}}'; do
        run helm template scorpio "${CHART}" -f "${BATS_FILE_TMPDIR}/platform.yaml" -f "$(targets "${target}")"
        echo "${target}: ${status} $(tail -1 <<<"${output}")"
        [ "$status" -ne 0 ]
        [[ "$output" == *"a notification target needs"* ]]
    done
}

@test "outside the cluster is open, without k3s's ranges and the metadata address" {
    [ "$(except "$(policy)")" = "10.42.0.0/16 10.43.0.0/16 169.254.169.254/32" ]
}

@test "the cluster's ranges and further blocked addresses are values; the metadata address stays blocked" {
    p=$(policy --set aaio.egressPolicy.podCidr=10.244.0.0/16 --set aaio.egressPolicy.serviceCidr=10.96.0.0/12 \
        --set 'aaio.egressPolicy.blockedCidrs={192.168.7.0/24}')
    [ "$(except "${p}")" = "10.244.0.0/16 10.96.0.0/12 169.254.169.254/32 192.168.7.0/24" ]
}

@test "the nodes' ranges are closed, except for the ingress ports" {
    p=$(policy --set 'aaio.egressPolicy.nodeCidrs={192.168.1.0/24,192.168.2.0/24}')
    [ "$(except "${p}")" = "10.42.0.0/16 10.43.0.0/16 169.254.169.254/32 192.168.1.0/24 192.168.2.0/24" ]
    r=$(rules "${p}" '.ipBlock.cidr == "192.168.2.0/24"')
    [ "$(jq length <<<"${r}")" = 1 ]
    [ "$(ports "${r}")" = "80 443 8000 8443" ]
}

@test "without the pod or the Service range the rendering fails and names the value" {
    for value in podCidr serviceCidr; do
        run helm template scorpio "${CHART}" -f "${BATS_FILE_TMPDIR}/platform.yaml" --set "aaio.egressPolicy.${value}="
        [ "$status" -ne 0 ]
        [[ "$output" == *"scorpio.egressPolicy.${value}"* ]]
    done
}

@test "switched off: no policy, and the same other objects" {
    objects='.kind + "/" + .metadata.name'
    args=(-n iff -f "${BATS_FILE_TMPDIR}/platform.yaml")
    off=$(helm template scorpio "${CHART}" "${args[@]}" --set aaio.egressPolicy.enabled=false | yq -N "${objects}" | sort)
    on=$(helm template scorpio "${CHART}" "${args[@]}" | yq -N "${objects}" | sort)
    [ "$(diff <(echo "${off}") <(echo "${on}") | grep '^[<>]')" = "> NetworkPolicy/scorpio-all-in-one-runner-egress" ]
}

@test "the installation says when the nodes aren't covered, when the policy is off, and that the plugin must enforce it" {
    run notes
    echo "${output}"
    [[ "$output" == *"WARNING: scorpio.egressPolicy.nodeCidrs is empty"* ]]
    [[ "$output" == *"only on a cluster whose network plugin enforces NetworkPolicies"* ]]
    run notes --set 'aaio.egressPolicy.nodeCidrs={192.168.1.0/24}'
    [[ "$output" != *WARNING* ]]
    [[ "$output" == *"only on a cluster whose network plugin enforces NetworkPolicies"* ]]
    run notes --set aaio.egressPolicy.enabled=false
    [[ "$output" == *"WARNING: the context broker's egress policy is off"* ]]
}

# The environments, through helmfile as the platform is installed.
helmfile_bin() {
    local candidate
    for candidate in "${RENDER_HELMFILE:-}" "${ROOT}/helm/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

# environment_policy <environment> [helmfile args]: the policy an installation gets
environment_policy() {
    local environment=$1
    shift
    (cd "${ROOT}/helm" && "${HELMFILE_BIN}" -e "${environment}" "$@" -l app=scorpio template 2>/dev/null) \
        | yq -o json 'select(.kind == "NetworkPolicy")'
}

@test "every environment renders the policy" {
    HELMFILE_BIN=$(helmfile_bin) || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    checked=0
    for environment in $(sed -n '/^environments:/,/^releases:/p' "${ROOT}/helm/helmfile.yaml" | sed '$d' \
        | yq '.environments | keys | .[]'); do
        p=$(environment_policy "${environment}")
        echo "${environment}: $(except "${p}")"
        [ "$(jq -r .metadata.name <<<"${p}")" = scorpio-all-in-one-runner-egress ]
        [[ "$(except "${p}")" == *" 169.254.169.254/32"* ]]
        checked=$((checked + 1))
    done
    [ "${checked}" -ge 5 ]
}

@test "what an environment sets in scorpio.egressPolicy reaches the policy, the rest comes from the chart" {
    HELMFILE_BIN=$(helmfile_bin) || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    p=$(environment_policy production --state-values-set scorpio.egressPolicy.podCidr=10.244.0.0/16)
    [ "$(except "${p}")" = "10.244.0.0/16 10.43.0.0/16 169.254.169.254/32" ]
}
