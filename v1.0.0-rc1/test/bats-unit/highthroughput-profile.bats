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
# The opt-in high-throughput profile (helm/README.md): the environments
# highthroughput and highthroughput-ci render the Flink cluster for the HashMap
# state backend, and the default environment renders it as before. The render
# tests need helmfile 0.149 (RENDER_HELMFILE, helm/helmfile or on the PATH) and helm.

HELM_DIR="${BATS_TEST_DIRNAME}/../../helm"

helmfile_bin() {
    local candidate
    for candidate in "${RENDER_HELMFILE:-}" "${HELM_DIR}/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

# Skips the test without helmfile 0.x or helm; called in the test itself, as
# skip ends only the shell it runs in.
require_render() {
    HELMFILE_BIN=$(helmfile_bin) || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    command -v helm >/dev/null || skip "no helm"
}

# render <environment>: the FlinkDeployment of the flink release
render() {
    (cd "${HELM_DIR}" && HELMFILE_ENVIRONMENT="$1" "${HELMFILE_BIN}" -l app=flink template 2>/dev/null) \
        | yq 'select(.kind == "FlinkDeployment")'
}

# environments <helmfile>: its environments section (the rest is a template)
environments() {
    sed -n '/^environments:/,/^releases:/p' "${HELM_DIR}/$1" | sed '$d'
}

conf() {  # conf <key>: a key of flinkConfiguration in the render on stdin
    yq ".spec.flinkConfiguration[\"$1\"]"
}

@test "the profile is HashMap with one slot, a small managed memory, 60 s checkpoints and parallelism 2" {
    file="${HELM_DIR}/environment/highthroughput.yaml"
    [ "$(yq '.flink.stateBackend' "${file}")" = hashmap ]
    [ "$(yq '.flink.taskmanager.slots' "${file}")" = 1 ]
    [ "$(yq '.flink.taskmanager.managedMemory' "${file}")" = 280m ]
    [ "$(yq '.flink.checkpointInterval' "${file}")" = "60 s" ]
    [ "$(yq '.flink.validationParallelism' "${file}")" = 2 ]
}

@test "both helmfiles know the profile's environments, as overlays on the default one" {
    for helmfile in helmfile.yaml helmfile-shacl.yaml; do
        for env in highthroughput highthroughput-ci; do
            values=$(environments "${helmfile}" | yq ".environments.${env}.values | join(\" \")")
            [[ "${values}" == "environment/default.yaml environment/highthroughput.yaml"* ]] \
                || { echo "${helmfile} ${env}: ${values}"; false; }
        done
    done
}

@test "the default environment renders the Flink cluster for RocksDB, as before" {
    require_render
    out=$(render default)
    [ "$(conf taskmanager.numberOfTaskSlots <<<"${out}")" = 3 ]
    [ "$(conf taskmanager.memory.process.size <<<"${out}")" = 2500m ]
    [ "$(conf taskmanager.memory.managed.size <<<"${out}")" = null ]
    [ "$(conf state.backend.rocksdb.localdir <<<"${out}")" = /tmp/rocksdb ]
    [ "$(conf pipeline.max-parallelism <<<"${out}")" = 4 ]
    [ "$(conf kubernetes.taskmanager.cpu.limit-factor <<<"${out}")" = null ]
    [ "$(yq '.spec.taskManager.resource.memory' <<<"${out}")" = 2500m ]
    [ "$(yq '.spec.taskManager.resource.cpu' <<<"${out}")" = 1 ]
}

@test "highthroughput renders one slot per TaskManager, its memory and CPU, and no RocksDB option" {
    require_render
    out=$(render highthroughput)
    [ "$(conf taskmanager.numberOfTaskSlots <<<"${out}")" = 1 ]
    [ "$(conf taskmanager.memory.process.size <<<"${out}")" = 4000m ]
    [ "$(conf taskmanager.memory.managed.size <<<"${out}")" = 280m ]
    [ "$(yq '.spec.taskManager.resource.memory' <<<"${out}")" = 4000m ]
    [ "$(yq '.spec.taskManager.resource.cpu' <<<"${out}")" = 2 ]
    run yq '.spec.flinkConfiguration | keys | .[] | select(test("rocksdb|state.backend.incremental"))' <<<"${out}"
    [ -z "${output}" ]
}

@test "highthroughput-ci sizes the TaskManagers for a hosted runner" {
    require_render
    out=$(render highthroughput-ci)
    [ "$(conf taskmanager.numberOfTaskSlots <<<"${out}")" = 1 ]
    [ "$(conf taskmanager.memory.process.size <<<"${out}")" = 1792m ]
    [ "$(conf taskmanager.memory.managed.size <<<"${out}")" = 128m ]
    [ "$(conf kubernetes.taskmanager.cpu.limit-factor <<<"${out}")" = "4.0" ]
    [ "$(yq '.spec.taskManager.resource.cpu' <<<"${out}")" = 0.5 ]
}

# install-platform.sh -e: the profile is checked against the environments of
# helm/helmfile.yaml before anything is installed, and an unknown name stops it.
@test "install-platform.sh refuses an unknown helmfile environment and names the known ones" {
    cd "${BATS_TEST_DIRNAME}/.."
    run bash ./install-platform.sh -e no-such-profile -c show
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"Unknown helmfile environment: no-such-profile"* ]]
    [[ "${output}" == *"default"* ]]
    [[ "${output}" == *"highthroughput"* ]]
    [[ "${output}" == *"highthroughput-ci"* ]]
}

@test "install-platform.sh takes the profile from HELMFILE_ENVIRONMENT when -e is not given" {
    cd "${BATS_TEST_DIRNAME}/.."
    HELMFILE_ENVIRONMENT=also-not-there run bash ./install-platform.sh -c show
    [ "${status}" -eq 1 ]
    [[ "${output}" == *"Unknown helmfile environment: also-not-there"* ]]
}
