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
# What the kafka chart sets up for the Debezium connectors (openspec
# gh-1518-connect-keeps-deletions): the snapshot mode always_from_slot, the
# heartbeat, its topics and the Job that creates its table.

CHART="${BATS_TEST_DIRNAME}/../../helm/charts/kafka"
VALUES="${BATS_TEST_DIRNAME}/../../helm/values.yaml.gotmpl"

# job_script: the Job's script, rendered with the values a platform has
job_script() {
    mkdir -p "${BATS_TEST_TMPDIR}/chart/templates"
    printf 'apiVersion: v2\nname: heartbeat\nversion: 0.1.0\n' > "${BATS_TEST_TMPDIR}/chart/Chart.yaml"
    cp "${CHART}/templates/heartbeat-tables-job.yaml" "${BATS_TEST_TMPDIR}/chart/templates/"
    helm template x "${BATS_TEST_TMPDIR}/chart" --set kafka.connect.heartbeatIntervalMs=5000,kafka.connect.heartbeatTable=debezium_heartbeat \
        --set externalRegistry4=r,clusterSvcName=acid-cluster,db.svcPort=5432,db.dbUser=ngb,db.secretPostfix=credentials,db.scorpioDb=ngb \
        --set flink.db.name=flink,flink.db.replicationUser=flink_repl_user,flink.db.writeUser=flink_writer_user
}

@test "both connectors start with always_from_slot and send a heartbeat every 5 s, which their tables leave out" {
    run python3 - "${CHART}/templates/kafkaConnector.yml" "${VALUES}" <<'PY'
import re, sys
template, values = open(sys.argv[1]).read(), open(sys.argv[2]).read()
docs = [d for d in re.split(r'^---', template, flags=re.M) if re.search(r'^kind: KafkaConnector\s*$', d, flags=re.M)]
assert len(docs) == 2
for d in docs:
    for line in ('snapshot.mode: {{ .Values.kafka.connect.snapshotMode }}', 'snapshot.mode.custom.name:', 'heartbeat.interval.ms:',
                 'heartbeat.action.query: "UPDATE public.{{ .Values.kafka.connect.heartbeatTable }} SET at = now() WHERE id = 1"',
                 'topic.heartbeat.prefix: __debezium-heartbeat'):
        assert line in d, line
    include = re.search(r'table\.include\.list: (.*)', d).group(1)
    assert 'heartbeat' not in include, include
for v in ('snapshotMode: custom', 'snapshotModeName: always_from_slot', 'heartbeatIntervalMs: 5000', 'heartbeatTable: debezium_heartbeat'):
    assert v in values, v
PY
    echo "${output}"
    [ "${status}" -eq 0 ]
}

# heartbeat_topics: the KafkaTopics, rendered with the values a platform has
heartbeat_topics() {
    mkdir -p "${BATS_TEST_TMPDIR}/topics/templates"
    printf 'apiVersion: v2\nname: topics\nversion: 0.1.0\n' > "${BATS_TEST_TMPDIR}/topics/Chart.yaml"
    cp "${CHART}/templates/heartbeat-topics.yaml" "${BATS_TEST_TMPDIR}/topics/templates/"
    helm template x "${BATS_TEST_TMPDIR}/topics" --set kafka.connect.heartbeatIntervalMs=5000,kafka.name=my-cluster \
        --set kafka.connect.debeziumTopicPrefix=iff,kafka.connect.rdfTopicPrefix=iff.ngsild
}

# A KafkaTopic named after its topic, __debezium-heartbeat.iff, was refused by
# the API server: a resource name has to start with a letter or a digit.
@test "the heartbeat topics keep an hour, under resource names that Kubernetes accepts" {
    command -v helm >/dev/null || skip "helm is not installed"
    run heartbeat_topics
    [ "${status}" -eq 0 ]
    rendered="${output}"
    [ "$(yq -N '.spec.topicName' <<<"${rendered}" | tr '\n' ' ')" = "__debezium-heartbeat.iff __debezium-heartbeat.iff.ngsild " ]
    for name in $(yq -N '.metadata.name' <<<"${rendered}"); do
        [[ "${name}" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$ ]] || { echo "not a resource name: ${name}"; false; }
    done
    [ "$(yq -N '.spec.config."retention.ms"' <<<"${rendered}" | sort -u)" = 3600000 ]
    [ "$(yq -N '.spec.config."segment.ms"' <<<"${rendered}" | sort -u)" = 3600000 ]
    [ "$(yq -N '.metadata.labels."strimzi.io/cluster"' <<<"${rendered}" | sort -u)" = my-cluster ]
}

@test "the Job creates the table in both databases on every install and upgrade, idempotently, and fails the release when it can't" {
    command -v helm >/dev/null || skip "helm is not installed"
    run job_script
    [ "${status}" -eq 0 ]
    rendered="${output}"
    script=$(yq '.spec.template.spec.containers[0].args[0]' <<<"${rendered}")
    [ "$(yq '.metadata.annotations."helm.sh/hook"' <<<"${rendered}")" = "post-install,post-upgrade" ]
    [[ "${script}" == *"set -euo pipefail"* ]]
    [[ "${script}" == *"CREATE TABLE IF NOT EXISTS public.debezium_heartbeat"* ]]
    [[ "${script}" == *"ON CONFLICT (id) DO NOTHING"* ]]
    # shellcheck disable=SC2016  # the script's own variables, literally
    [[ "${script}" == *'table "ngb" "$PGUSER" "$PGPASSWORD"'* ]]
    # shellcheck disable=SC2016
    [[ "${script}" == *'table "flink" "$FLINK_PGUSER" "$FLINK_PGPASSWORD" "flink_repl_user"'* ]]
    # the owner's password only from its Secret
    [ "$(yq '.spec.template.spec.containers[0].env[] | select(.name == "PGPASSWORD") | .valueFrom.secretKeyRef.name' <<<"${rendered}")" = "ngb.acid-cluster.credentials" ]
    # in the knowledge's database as the user that creates its tables, with its own Secret
    [ "$(yq '.spec.template.spec.containers[0].env[] | select(.name == "FLINK_PGUSER") | .value' <<<"${rendered}")" = "flink_writer_user" ]
    [ "$(yq '.spec.template.spec.containers[0].env[] | select(.name == "FLINK_PGPASSWORD") | .valueFrom.secretKeyRef.name' <<<"${rendered}")" = "flink-writer-user.acid-cluster.credentials" ]
    [ "$(yq '.spec.backoffLimit' <<<"${rendered}")" = 3 ]
}
