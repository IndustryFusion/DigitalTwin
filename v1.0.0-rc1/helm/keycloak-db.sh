#!/bin/bash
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
# Dumps Keycloak's database alone, and restores such a dump: the way back from a
# Keycloak upgrade (README.md, Keycloak on Upgrade and Rollback).
#
#   keycloak-db.sh dump <file>      writes a new file that only you can read
#   keycloak-db.sh restore <file>   puts the database back to the dump's state
#
# A dump holds every password hash and client secret of Keycloak. A restore refuses to
# run while a Keycloak pod exists. It loads the dump into a new database first and then
# swaps the two, so a failed restore changes nothing; the replaced database stays, and
# the script prints how to drop it. The platform's other databases are not touched.

set -euo pipefail

NAMESPACE=${NAMESPACE:-iff}
DATABASE=${DATABASE:-keycloakdb}
CLUSTER=${CLUSTER:-acid-cluster}

usage() {
    echo "Usage: $(basename "$0") dump|restore <file>" >&2
    exit 2
}
[ $# -eq 2 ] || usage
command=$1
file=$2

master_pod() {
    kubectl -n "${NAMESPACE}" get pods -l "cluster-name=${CLUSTER},spilo-role=master" -o name
}
pod=$(master_pod)
if [ -z "${pod}" ] || [ "$(wc -l <<<"${pod}")" -ne 1 ]; then
    echo "ERROR: there is not exactly one master of the database cluster ${CLUSTER} in namespace ${NAMESPACE}" >&2
    exit 1
fi
in_db() {  # in_db <command...>: in the master's container, as the superuser on the local socket
    kubectl -n "${NAMESPACE}" exec -i "${pod}" -c postgres -- "$@"
}
# from_dump <pg_restore options...>: pg_restore with the dump on stdin. It may stop before the
# end of the dump, and kubectl would then wait forever to send the rest: so the rest is read.
from_dump() {
    # shellcheck disable=SC2016 # expanded in the container
    in_db sh -c 'pg_restore "$@"; rc=$?; cat > /dev/null; exit "${rc}"' pg_restore "$@"
}
sql() {  # sql <statement>
    in_db psql -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt -c "$1" < /dev/null
}

case "${command}" in
    dump)
        if [ -e "${file}" ]; then
            echo "ERROR: ${file} exists; a dump is never overwritten" >&2
            exit 1
        fi
        umask 077
        # an incomplete dump must not look like a good one
        trap 'rm -f "${file}.part"' EXIT
        # umask is not enough: a directory's default ACL overrides it
        : > "${file}.part"
        chmod 600 "${file}.part"
        in_db pg_dump -U postgres -Fc "${DATABASE}" < /dev/null > "${file}.part"
        from_dump -f /dev/null < "${file}.part"
        mv "${file}.part" "${file}"
        echo "Database ${DATABASE} dumped to ${file}. It holds password hashes and client secrets: keep it as safe as they are, and delete it once the upgrade is accepted."
        ;;
    restore)
        if [ ! -s "${file}" ]; then
            echo "ERROR: ${file} does not exist or is empty" >&2
            exit 1
        fi
        running=$(kubectl -n "${NAMESPACE}" get pods -l app=keycloak,app.kubernetes.io/managed-by=keycloak-operator -o name)
        if [ -n "${running}" ]; then
            echo "ERROR: Keycloak runs (${running//$'\n'/ }); nothing was changed. Stop it first:" >&2
            echo "  kubectl -n ${NAMESPACE} patch keycloak keycloak --type merge -p '{\"spec\":{\"instances\":0}}'" >&2
            exit 1
        fi
        from_dump -f /dev/null < "${file}"
        stamp=$(date -u +%Y%m%d%H%M%S)
        new="${DATABASE}_new_${stamp}"
        old="${DATABASE}_before_${stamp}"
        owner=$(sql "select pg_get_userbyid(datdba) from pg_database where datname = '${DATABASE}'")
        if [ -z "${owner}" ]; then
            echo "ERROR: there is no database ${DATABASE}" >&2
            exit 1
        fi
        sql "create database \"${new}\" owner \"${owner}\" template template0"
        # --clean: a dump may create what a new database already has, such as the schema public
        if ! from_dump -U postgres --clean --if-exists --exit-on-error -d "${new}" < "${file}"; then
            sql "drop database \"${new}\""
            echo "ERROR: the dump could not be restored; the database ${DATABASE} is unchanged" >&2
            exit 1
        fi
        sql "select pg_terminate_backend(pid) from pg_stat_activity where datname = '${DATABASE}'" > /dev/null
        # one transaction: there is never a moment without the database
        sql "begin; alter database \"${DATABASE}\" rename to \"${old}\"; alter database \"${new}\" rename to \"${DATABASE}\"; commit"
        echo "Database ${DATABASE} is back to the state of ${file}. The replaced one is ${old}; drop it when Keycloak works again:"
        echo "  kubectl -n ${NAMESPACE} exec ${pod} -c postgres -- psql -U postgres -c 'drop database \"${old}\"'"
        ;;
    *) usage ;;
esac
