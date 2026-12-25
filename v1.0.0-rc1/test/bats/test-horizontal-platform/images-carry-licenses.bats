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
# The images the platform runs carry their license files (#1527): read in the
# running containers, so it also holds for what the cluster really pulled.

bats_require_minimum_version 1.5.0

NAMESPACE=iff

# "<image name> <pod> <container>" of every running container of our images, each image once
our_images() {
    kubectl -n "${NAMESPACE}" get pods --field-selector=status.phase=Running -o json \
        | jq -r '.items[] | .metadata.name as $pod | .spec.containers[]
                 | select(.image | test("ibn40/")) | "\(.image | sub(".*ibn40/"; "") | sub("[:@].*"; "")) \($pod) \(.name)"' \
        | sort -u -k1,1
}

@test "every image of ours that runs has /licenses with its license and where the rest is" {
    run -0 our_images
    echo "${output}"
    # kms-deployer runs as a Job only
    for name in debezium-postgresql-connector flink-operator flink-services-operator flink-sql-gateway \
                fuseki kafka-bridge keycloak scorpio-all-in-one-runner; do
        grep -q "^${name} " <<< "${output}" || { echo "${name} does not run"; false; }
    done
    while read -r name pod container; do
        for file in LICENSE README.md; do
            text="$(kubectl -n "${NAMESPACE}" exec "${pod}" -c "${container}" -- cat "/licenses/${file}" < /dev/null)" \
                || { echo "${name}: no /licenses/${file}"; false; }
            [ -n "${text}" ]
        done
        case "${name}" in
            scorpio*) grep -q "NEC" <<< "$(kubectl -n "${NAMESPACE}" exec "${pod}" -c "${container}" -- cat /licenses/LICENSE < /dev/null)" ;;
            *) kubectl -n "${NAMESPACE}" exec "${pod}" -c "${container}" -- cat /licenses/NOTICE < /dev/null | grep -q "IndustryFusion" ;;
        esac || { echo "${name}: not its own license"; false; }
    done <<< "${output}"
}
