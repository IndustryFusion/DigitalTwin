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
# The upgrade of the Flink operator by helm/README.md, "Upgrading the
# Platform" (#1533): Core Services runs the jar of the operator's image, so
# install_operators.sh flink with the platform's new version brings the
# operator to that image and starts Core Services again from it. The image is
# the running one under a new tag, so nothing else changes. Last in its
# suite: Core Services runs again before the next suite starts.

NAMESPACE=iff
ROOT="${BATS_TEST_DIRNAME}/../../.."

operator_image() { kubectl -n "${NAMESPACE}" get deployment flink-kubernetes-operator -o jsonpath='{.spec.template.spec.containers[0].image}'; }
core_services() { kubectl -n "${NAMESPACE}" get flinksessionjob core-services-job -o jsonpath="{.status.jobStatus.$1}"; }

runs_again() { # runs_again <old job id>
    local id state
    id=$(core_services jobId) && state=$(core_services state) || return 1
    echo "Core Services: job ${id}, ${state}"
    [ -n "${id}" ] && [ "${id}" != "$1" ] && [ "${state}" = RUNNING ]
}

operator_runs() { # operator_runs <image>: every pod of the operator runs it, and is ready
    local pods
    pods=$(kubectl -n "${NAMESPACE}" get pods -l app.kubernetes.io/name=flink-kubernetes-operator \
        -o jsonpath='{range .items[*]}{.spec.containers[0].image} {.status.containerStatuses[0].ready}{"\n"}{end}')
    echo "${pods}"
    [ -n "${pods}" ] && ! grep -qv "^$1 true$" <<<"${pods}"
}

wait_for() { # wait_for <seconds> <command...>
    local end=$((SECONDS + $1)); shift
    until "$@"; do
        [ "${SECONDS}" -lt "${end}" ] || return 1
        sleep 5
    done
}

@test "install_operators.sh flink brings the operator to the platform's new version and restarts Core Services from it" {
    old_image=$(operator_image)
    repo=${old_image%:*}
    new_tag="upgrade-$(date +%s)"
    docker pull -q "${old_image}" >/dev/null
    docker tag "${old_image}" "${repo}:${new_tag}"
    docker push -q "${repo}:${new_tag}" >/dev/null
    old_job=$(core_services jobId)
    [ -n "${old_job}" ]

    # A checkout of the new version: its .env names the version (DOCKER_TAG), and
    # LOCAL=true the registry the platform was installed from.
    checkout="${BATS_TEST_TMPDIR}/checkout"
    mkdir -p "${checkout}"
    cp -r "${ROOT}/helm" "${checkout}/"
    sed "s/^DOCKER_TAG=.*/DOCKER_TAG=${new_tag}/" "${ROOT}/.env" > "${checkout}/.env"
    run env LOCAL=true bash -c "cd '${checkout}/helm' && bash ./install_operators.sh flink"
    echo "${output}"
    [ "${status}" -eq 0 ]

    [ "$(operator_image)" = "${repo}:${new_tag}" ]
    wait_for 300 operator_runs "${repo}:${new_tag}"
    wait_for 600 runs_again "${old_job}"
}
