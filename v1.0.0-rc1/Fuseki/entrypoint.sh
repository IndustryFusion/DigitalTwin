#!/bin/bash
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

set -e

# Build one --tdb2 --loc=<path> /<realm> argument group per realm.
# FUSEKI_REALMS is a space-separated list supplied via the K8s env var.
# FUSEKI_PORT: the port Fuseki listens on (default 3030). FUSEKI_LOCALHOST=true
# binds it to the pod's loopback only: in the platform an nginx sidecar in the
# same pod is the only way in, with a read-only and a full port (#1370).
# Options go before the dataset arguments.
ARGS=(--port="${FUSEKI_PORT:-3030}")
if [ "${FUSEKI_LOCALHOST:-false}" = "true" ]; then
    ARGS+=(--localhost)
fi
for realm in ${FUSEKI_REALMS}; do
    mkdir -p "/fuseki/databases/${realm}"
    ARGS+=(--tdb2 --update --loc="/fuseki/databases/${realm}" "/${realm}")
done

exec java ${JVM_ARGS} -cp /opt/fuseki/fuseki-server.jar \
    org.apache.jena.fuseki.main.cmds.FusekiMainCmd "${ARGS[@]}"
