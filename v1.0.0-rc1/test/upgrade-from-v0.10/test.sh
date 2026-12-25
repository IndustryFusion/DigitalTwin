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
# The upgrade from the release v0.10 to this checkout (#1438): v0.10 installed
# as its README says, with its images from Docker Hub; data, users, a device
# and an open alert put in (before.bats); the upgrade done as helm/README.md,
# "Upgrading the Platform", says, from this checkout with its images in the
# local registry; then what has to hold after it (after.bats).
#
# The scripts of v0.10 change the machine they run on (/etc/hosts, the
# kubeconfig, sudo). This runs only on a fresh GitHub-hosted runner, in the
# cluster prepare-platform-for-github-runner.sh made: never on the self-hosted
# runner, never on a workstation.
#
# test.sh <platform images archive>: the images of this checkout, as the K8s
# e2e workflow's images job saves them (test/platform-images.sh save).

set -euo pipefail

OLD_TAG=v0.10
IMAGES=${1:?the archive of the platform images of this checkout}
NEW=$(cd "$(dirname "$0")/../.." && pwd)
WORK=$(mktemp -d)
OLD="${WORK}/old"
HERE="${NEW}/test/upgrade-from-v0.10"

step() { printf '\n=== %s  %s\n' "$(date +%T)" "$*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }
trap 'echo "FAIL: line ${LINENO}: ${BASH_COMMAND}" >&2' ERR
set -E

# --------------------------------------------------------------------------
step "Only on a fresh GitHub-hosted runner"
[ -z "${SELF_HOSTED_RUNNER:-}" ] || fail "SELF_HOSTED_RUNNER is set: the scripts of ${OLD_TAG} must not run on the self-hosted runner"
if [ "${GITHUB_ACTIONS:-}" != true ] || [ "${RUNNER_ENVIRONMENT:-}" != github-hosted ]; then
    fail "not a GitHub-hosted runner (GITHUB_ACTIONS=${GITHUB_ACTIONS:-}, RUNNER_ENVIRONMENT=${RUNNER_ENVIRONMENT:-})"
fi

# --------------------------------------------------------------------------
step "${OLD_TAG} as its README installs it"
git -C "${NEW}" fetch -q --depth=1 origin "refs/tags/${OLD_TAG}:refs/tags/${OLD_TAG}"
mkdir -p "${OLD}"
git -C "${NEW}" archive "${OLD_TAG}" | tar -x -C "${OLD}"
# The README of a release: "edit the file .env to contain the respective tag". The tag's own .env
# names an older version whose images are no longer on Docker Hub.
sed -i "s/^DOCKER_TAG=.*/DOCKER_TAG=${OLD_TAG}/" "${OLD}/.env"
cp "${NEW}/helm/helmfile" "${OLD}/helm/helmfile"
(cd "${OLD}/test/bats" && bash ./prepare-test.sh)
(cd "${OLD}/test" && bash ./install-platform.sh -c all)
bash "${NEW}/test/setup-local-ingress.sh"
bash "${NEW}/test/wait-for-flink-jobs.sh" 900

step "${OLD_TAG}'s validation, with the public test model"
(cd "${OLD}/semantic-model/shacl2flink" && make setup && \
    make flink-deploy SHACL=tests/e2e-kms/shacl.ttl KNOWLEDGE=tests/e2e-kms/knowledge.ttl)

# --------------------------------------------------------------------------
step "What has to survive the upgrade"
(cd "${NEW}/test/bats" && bash ./prepare-test.sh)
(exec sudo -E kubefwd -n iff svc) &
bash "${NEW}/test/wait-for-kubefwd.sh" 180 || { sudo killall kubefwd; fail "kubefwd"; }
UPGRADE_STATE="${WORK}/state" bats "${HERE}/before.bats" || { sudo killall kubefwd; fail "before the upgrade"; }
sudo killall kubefwd || true

# --------------------------------------------------------------------------
step "The upgrade, as helm/README.md says: from a checkout of the new version"
bash "${NEW}/test/platform-images.sh" load "${IMAGES}"
# 1. the Flink operator, with Core Services in its image (install_operators.sh takes the version from .env)
(cd "${NEW}/helm" && LOCAL=true bash ./install_operators.sh flink)
# 2. Keycloak 25 to 26, as helm/README.md "Keycloak on Upgrade and Rollback" says: the sign-ins the
#    new limits end, the dump of Keycloak's database, the operator, the keycloak release, whose Job
#    keycloak-xana-identity adjusts the realm, and the check of that Job's log
(cd "${NEW}/helm" && bash ./list-offline-sessions.sh)
(cd "${NEW}/helm" && bash ./keycloak-db.sh dump "${WORK}/keycloak-25.dump" && [ -s "${WORK}/keycloak-25.dump" ])
kubectl -n iff get keycloak keycloak -o jsonpath='{.spec.image}'; echo
(cd "${NEW}/helm" && LOCAL=true bash ./install_operators.sh keycloak)
# shellcheck source=/dev/null
(cd "${NEW}/helm" && . ./env.sh && ./helmfile -l app=keycloak apply --set "mainRegistry=${LOCAL_REGISTRY}" --set "mainVersion=${DOCKER_TAG}")
identity_log=$(kubectl -n iff logs job/keycloak-xana-identity --all-containers 2>&1) || true
echo "${identity_log}"
kubectl -n iff get job keycloak-xana-identity -o wide || true
if [ -z "${identity_log}" ] || grep -q ERROR <<<"${identity_log}"; then
    fail "the Job keycloak-xana-identity did not adjust the realm (helm/README.md, Keycloak on Upgrade and Rollback, step 4)"
fi
# 3. Velero's chart and CRDs, which helmfile.yaml takes from the checkout
(cd "${NEW}/helm" && bash ./install_operators.sh velero)
# 4. the other charts, with the --set options of the installation: here the local registry and this
#    checkout's version, which install-platform.sh -l gives as well
# shellcheck source=/dev/null
(cd "${NEW}/helm" && . ./env.sh && ./helmfile sync --set "mainRegistry=${LOCAL_REGISTRY}" --set "mainVersion=${DOCKER_TAG}")
# before.bats stopped Kafka Connect, so that changes wait for it across the upgrade. helm's
# three-way merge keeps a field both charts leave as it is, so the sync doesn't start it again:
# the test does, and Connect comes up on Debezium 3.1.3 with those changes in the slot.
kubectl -n iff patch kafkaconnect kafka-connect --type merge -p '{"spec":{"replicas":1}}'
# Where Debezium 3.1.3 starts reading on its first start: from the offset Debezium 1.8.1 stored
# ("Found previous offset", with its LSN) or from the slot alone ("No previous offset", then a
# snapshot). The validation's redeploy restarts Connect, so this log is read now (#1438, 2b).
first_start() {
    kubectl -n iff logs -l strimzi.io/kind=KafkaConnect --tail=-1 2>/dev/null \
        | grep -E 'Found previous (partition )?offset|No previous offset|Snapshot ended|Streaming requested from LSN|Snapshot (step|completed)' || true
}
for _ in $(seq 120); do
    lines=$(first_start)
    if [ "$(grep -cE 'entity-table-connector.*(Found previous offset|No previous offset)' <<<"${lines}")" -ge 1 ] \
        && [ "$(grep -cE 'rdf-table-connector.*(Found previous offset|No previous offset)' <<<"${lines}")" -ge 1 ]; then
        break
    fi
    sleep 5
done
first_start | tee "${WORK}/state.connect-first-start" | cut -c1-400
grep -qE '(Found previous offset|No previous offset)' "${WORK}/state.connect-first-start" \
    || fail "Kafka Connect logged no offset decision on its first start on Debezium 3.1.3"
bash "${NEW}/test/wait-for-flink-jobs.sh" 900
# 5. the validation again
(cd "${NEW}/semantic-model/shacl2flink" && make setup && \
    make flink-deploy SHACL=tests/e2e-kms/shacl.ttl KNOWLEDGE=tests/e2e-kms/knowledge.ttl)

# --------------------------------------------------------------------------
step "What holds after the upgrade"
(exec sudo -E kubefwd -n iff svc) &
bash "${NEW}/test/wait-for-kubefwd.sh" 180 || { sudo killall kubefwd; fail "kubefwd"; }
rc=0
UPGRADE_STATE="${WORK}/state" bats "${HERE}/after.bats" || rc=1
# The default users and the XANA clients, and Keycloak's version: Keycloak's own suites
(cd "${NEW}/test/bats" && DEBUG=true bats test-keycloak) || rc=1
sudo killall kubefwd || true
# The validation and its alerts: shacl2flink's e2e deploys the public test model again,
# sends violations and asserts the alerts on Kafka
# UPGRADED_FROM: the topics v0.10's broker created were adopted, not created, by Strimzi
(cd "${NEW}/semantic-model/shacl2flink" && UPGRADED_FROM=v0.10 make test-flink-e2e) || rc=1
[ "${rc}" = 0 ] || fail "after the upgrade"
step PASS
