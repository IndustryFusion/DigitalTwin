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
# The Fuseki pod (#1370): Fuseki answers on its pod's loopback, and its
# proxy is the way in. The kubelet resolves a probe's named port in the
# probe's own container only, so a probe of Fuseki's container that names a
# port of the proxy never succeeds.

ROOT="${BATS_TEST_DIRNAME}/../.."
CHART="${ROOT}/helm/charts/fuseki"

containers() {  # containers [helm args]: the Deployment's containers as JSON
    helm template fuseki "${CHART}" "$@" \
        | yq -o json 'select(.kind == "Deployment" and .metadata.name == "fuseki") | .spec.template.spec.containers'
}

@test "a probe names only a port of its own container" {
    wrong=$(containers | jq -r '.[] | . as $c
        | [.livenessProbe, .readinessProbe, .startupProbe][] | select(. != null)
        | (.httpGet.port // .tcpSocket.port) | select(type == "string")
        | select(([$c.ports[]?.name] | index(.)) == null)
        | "\($c.name): \(.)"')
    [ -z "${wrong}" ] || { echo "named port not in its container: ${wrong}"; false; }
}

@test "Fuseki's container is asked for its health through the proxy's read-only port" {
    fuseki=$(containers | jq -c '.[] | select(.name == "fuseki")')
    [ "$(jq -r .livenessProbe.httpGet.port <<<"${fuseki}")" = 3030 ]
    [ "$(jq -r .readinessProbe.httpGet.port <<<"${fuseki}")" = 3030 ]
    [ "$(jq -r .livenessProbe.httpGet.path <<<"${fuseki}")" = '/$/ping' ]
}

@test "the probe follows the proxy's read port" {
    fuseki=$(containers --set fuseki.proxy.readPort=4030 | jq -c '.[] | select(.name == "fuseki")')
    [ "$(jq -r .readinessProbe.httpGet.port <<<"${fuseki}")" = 4030 ]
}
