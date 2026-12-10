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
# The KMS deployer image (openspec gh-1328-kms-deployer) and the platform it
# deploys to: the same Kafka, helm, helm-diff and helmfile, and the entrypoint
# the admission policy admits.

ROOT="${BATS_TEST_DIRNAME}/../.."
DOCKERFILE="${ROOT}/semantic-model/kms-deployer/Dockerfile"

arg() {  # arg <name>: its default in the Dockerfile
    sed -n "s/^ARG $1=//p" "${DOCKERFILE}"
}

@test "the image's Kafka clients are the broker's version" {
    broker=$(awk '$1 == "version:" { print $2; exit }' "${ROOT}/helm/charts/kafka/templates/KafkaCluster.yaml")
    [ -n "${broker}" ]
    [ "$(arg KAFKA_VERSION)" = "${broker}" ]
}

@test "the image's helm, helm-diff and helmfile are the platform's" {
    prepare="${ROOT}/test/prepare-platform.sh"
    grep -q "helm-$(arg HELM_VERSION)-linux-amd64" "${prepare}"
    grep -q "helm-diff --version $(arg HELM_DIFF_VERSION)" "${prepare}"
    grep -q "helmfile_$(arg HELMFILE_VERSION)_linux_amd64" "${prepare}"
}

@test "the image runs the entrypoint the chart's Job and admission policy name" {
    grep -q '^CMD \["python3", "-m", "kms_deployer.main"\]' "${DOCKERFILE}"
    grep -q '\["python3", "-m", "kms_deployer.main"\]' "${ROOT}/helm/charts/kms-deployer/templates/_helpers.tpl"
}

@test "the Job's Role covers every kind of the shacl chart and the cluster check of its lookups" {
    command -v helm >/dev/null || skip "no helm"
    rendered=$(helm template t "${ROOT}/helm/charts/kms-deployer" -n iff)
    role=$(awk '/^kind: Role$/ { on = 1 } on && /^---/ { exit } on' <<<"${rendered}")
    for kind in beamsqlstatementsets beamsqltables beamsqlviews flinkpythonudfs kafkatopics configmaps secrets; do
        grep -q "\"${kind}\"" <<<"${role}" || { echo "missing: ${kind}"; false; }
    done
    for py in create_ngsild_tables.py create_rdf_table.py; do
        grep -q 'lookup "v1" "Namespace" "" "kube-system"' "${ROOT}/semantic-model/shacl2flink/${py}"
    done
    cluster=$(awk '/^kind: ClusterRole$/ { on = 1 } on && /^---/ { exit } on' <<<"${rendered}")
    grep -q '"kube-system"' <<<"${cluster}"
    [ "$(grep -c 'verbs:' <<<"${cluster}")" -eq 1 ]
}

@test "the shacl release creates no namespace: the Job may not, and the platform's exists" {
    awk '/^- name: shacl$/ { on = 1 } on' "${ROOT}/helm/helmfile-shacl.yaml" | grep -q '^  createNamespace: false$'
}

@test "the image records the hash of its build inputs where the deployer reads it (dry-run cache)" {
    line=$(grep -n 'BUILD_ID$' "${DOCKERFILE}" | cut -d: -f1)
    [ -n "${line}" ]
    copies=$(grep -n '^COPY' "${DOCKERFILE}" | tail -1 | cut -d: -f1)
    user=$(grep -n '^USER' "${DOCKERFILE}" | cut -d: -f1)
    [ "${line}" -gt "${copies}" ] && [ "${line}" -lt "${user}" ]
    for input in helm semantic-model/shacl2flink semantic-model/SemForge-SDK; do
        sed -n "$((line - 3)),${line}p" "${DOCKERFILE}" | grep -q " ${input}"
    done
    grep -q "BUILD_ID_FILE = '/opt/kms-deployer/BUILD_ID'" "${ROOT}/semantic-model/kms-deployer/kms_deployer/main.py"
}

