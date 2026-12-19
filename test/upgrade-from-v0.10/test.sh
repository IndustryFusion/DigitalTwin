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
# 2. Keycloak's operator (helm/README.md, Keycloak on Upgrade and Rollback)
(cd "${NEW}/helm" && LOCAL=true bash ./install_operators.sh keycloak)
# 3. Velero's chart and CRDs, which helmfile.yaml takes from the checkout
(cd "${NEW}/helm" && bash ./install_operators.sh velero)
# 4. the charts, with the --set options of the installation: here the local registry and this
#    checkout's version, which install-platform.sh -l gives as well
# shellcheck source=/dev/null
(cd "${NEW}/helm" && . ./env.sh && ./helmfile sync --set "mainRegistry=${LOCAL_REGISTRY}" --set "mainVersion=${DOCKER_TAG}")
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
(cd "${NEW}/semantic-model/shacl2flink" && make test-flink-e2e) || rc=1
[ "${rc}" = 0 ] || fail "after the upgrade"
step PASS
