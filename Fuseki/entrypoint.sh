#!/bin/bash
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
