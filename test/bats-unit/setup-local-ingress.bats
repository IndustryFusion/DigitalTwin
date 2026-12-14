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
# The local setup resolves the platform's ingress names, xana.local among them
# (the redirect URI of XANA's operator client), in the cluster's CoreDNS and in
# /etc/hosts, and a second run replaces its hosts line instead of adding one.
# A temporary file stands in for /etc/hosts; nothing needs sudo or a cluster.

bats_require_minimum_version 1.5.0

SCRIPT="${BATS_TEST_DIRNAME}/../setup-local-ingress.sh"

setup() {
    # the script under test, whose functions use SUDO and HOSTS
    # shellcheck disable=SC1090,SC1091,SC2034
    source "${SCRIPT}"
    # shellcheck disable=SC2034
    SUDO=""
    HOSTS="${BATS_TEST_TMPDIR}/hosts"
    printf '127.0.0.1 localhost\n::1 localhost ip6-localhost\n' > "${HOSTS}"
}

@test "sourcing the script only defines its functions" {
    run -0 bash -c "source '${SCRIPT}'; type -t coredns_configmap update_hosts main"
    [ "${output}" = $'function\nfunction\nfunction' ]
}

@test "CoreDNS answers every local ingress name with the ingress IP, xana and fuseki among them" {
    block=$(coredns_configmap 172.21.0.4)
    grep -qxF '      match (keycloak|ngsild|mqtt|alerta|pgrest|fuseki|xana)\.local\.$' <<<"${block}"
    grep -qxF '      answer "{{ .Name }} 60 IN A 172.21.0.4"' <<<"${block}"
    grep -qxF '  name: coredns-custom' <<<"${block}"
    grep -qxF '  namespace: kube-system' <<<"${block}"
}

@test "the hosts line names every local ingress host, xana.local among them" {
    update_hosts "${HOSTS}" 172.21.0.4
    grep -qxF '172.21.0.4 keycloak.local alerta.local ngsild.local pgrest.local fuseki.local xana.local # DigitalTwin local ingress' "${HOSTS}"
    # the other lines stay
    grep -qxF '127.0.0.1 localhost' "${HOSTS}"
    grep -qxF '::1 localhost ip6-localhost' "${HOSTS}"
}

@test "a second run replaces the hosts line, with the new IP, instead of adding one" {
    update_hosts "${HOSTS}" 172.21.0.4
    update_hosts "${HOSTS}" 172.21.0.9
    [ "$(grep -c 'DigitalTwin local ingress$' "${HOSTS}")" = 1 ]
    grep -q '^172.21.0.9 keycloak.local ' "${HOSTS}"
    run grep -q '^172.21.0.4 ' "${HOSTS}"
    [ "${status}" -ne 0 ]
    [ "$(wc -l < "${HOSTS}")" = 3 ]
}

@test "the lines earlier versions appended are replaced too" {
    echo '172.21.0.2 keycloak.local alerta.local ngsild.local pgrest.local fuseki.local' >> "${HOSTS}"
    echo '172.21.0.2 keycloak.local alerta.local ngsild.local pgrest.local fuseki.local' >> "${HOSTS}"
    update_hosts "${HOSTS}" 172.21.0.4
    [ "$(grep -c 'keycloak\.local' "${HOSTS}")" = 1 ]
    grep -q '^172.21.0.4 keycloak.local .* xana.local # DigitalTwin local ingress$' "${HOSTS}"
}

@test "a hosts line of someone else's that names one of the hosts stays" {
    echo '10.0.0.5 keycloak.local # my own' >> "${HOSTS}"
    update_hosts "${HOSTS}" 172.21.0.4
    grep -qxF '10.0.0.5 keycloak.local # my own' "${HOSTS}"
}
