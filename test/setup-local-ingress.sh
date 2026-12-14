#!/bin/bash
# Copyright (c) 2022 Intel Corporation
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

# The local host names of the platform's ingresses, in the cluster's CoreDNS and
# in /etc/hosts. xana.local is XANA's (its operator client's redirect URI);
# mqtt.local is reached only from inside the cluster.
COREDNS_HOSTS="keycloak|ngsild|mqtt|alerta|pgrest|fuseki|xana"
ETC_HOSTS="keycloak.local alerta.local ngsild.local pgrest.local fuseki.local xana.local"
HOSTS_MARKER="# DigitalTwin local ingress"

# coredns_configmap <ip>: the ConfigMap that answers the local names with the ingress IP
coredns_configmap() {
    cat <<EOF
apiVersion: v1
data:
  customhosts.override: |
    template IN A {
      match (${COREDNS_HOSTS})\.local\.$
      answer "{{ .Name }} 60 IN A $1"
      fallthrough
    }
kind: ConfigMap
metadata:
  name: coredns-custom
  namespace: kube-system
EOF
}

# update_hosts <hosts file> <ip>: replaces this script's line, or adds it, so
# that a second run doesn't add another; also drops the lines earlier versions of
# this script appended (the same names without the marker)
update_hosts() {
    local file=$1 ip=$2 tmp
    tmp=$(mktemp)
    grep -v -e "${HOSTS_MARKER}\$" \
        -e '^[0-9.]* keycloak\.local alerta\.local ngsild\.local pgrest\.local fuseki\.local$' "${file}" > "${tmp}" || true
    echo "${ip} ${ETC_HOSTS} ${HOSTS_MARKER}" >> "${tmp}"
    ${SUDO} cp "${tmp}" "${file}"
    rm -f "${tmp}"
}

main() {
    if [ -z "${SELF_HOSTED_RUNNER}" ]; then
        SUDO=sudo
    fi

    # Create custom CoreDNS ConfigMap
    # ----------------------------------
    while [ -z "$INGRESS_IP" ]; do
        INGRESS_IP=$(kubectl -n iff get ingress/keycloak-iff-ingress -o jsonpath=\{".status.loadBalancer.ingress[0].ip"\})
        echo waiting for ingress to provide IP-Address
        sleep 1
    done

    coredns_configmap "${INGRESS_IP}" | kubectl apply -f -
    # Restart coredns
    # ---------------
    COREDNS_POD=$(kubectl -n kube-system get pod --selector=k8s-app=kube-dns -o jsonpath=\{".items[0].metadata.name"\})
    kubectl -n kube-system delete pod "${COREDNS_POD}"

    # Update /etc/hosts
    # -----------------
    echo Update hostfile for local api
    echo ------------------
    update_hosts "${HOSTS_FILE:-/etc/hosts}" "${INGRESS_IP}"
}

# Sourcing the script (as its unit test does) only defines the functions.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
