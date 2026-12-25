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
# What the platform's Debezium connectors write, pinned (#976): runs the
# platform's Kafka Connect image with both connectors in one worker, as
# helm/charts/kafka/templates/kafkaConnector.yml configures them, against the
# entity and rdf tables of init.sql, then inserts, updates and deletes a row
# in each, and checks
#   1. the topic names: iff.ngsild.public.entity and iff.rdf, nothing else;
#   2. the records of both topics (key, tombstone or not, value) against
#      expected/, with the values that change per run masked (LSN, txId,
#      timestamps of the change);
#   3. the two log lines the platform watchdog and shacl_resync.sh match
#      ("Snapshot step 1 - Preparing", "Snapshot ended with SnapshotResult
#      [status=COMPLETED"), once per connector;
#   4. a lost replication slot (Connect stopped, rdf_slot dropped and
#      re-created, a row written meanwhile, as after a failover): the
#      connector starts again, re-snapshots (snapshot.mode always) and the
#      row reaches iff.rdf;
#   6. the heartbeat table, created by the script of the chart's Job, run
#      twice; the heartbeat topics, and no heartbeat in the platform's topics;
#   5. the changes made while Connect is down (openspec
#      gh-1518-connect-keeps-deletions): a deletion, two values of a row and a
#      row created and deleted reach the topic after the restart, in their
#      order and before the snapshot. SNAPSHOT_MODE=always shows them lost.
# A Debezium upgrade that changes any of this fails here, with the diff.
#
# usage: test.sh [--update]      (CONNECT_IMAGE overrides the image;
#                                 --update rewrites expected/ from this run)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
cd "$HERE" || exit 1
. "$ROOT/.env"
export CONNECT_IMAGE=${CONNECT_IMAGE:-${DOCKER_PREFIX:-ibn40}/debezium-postgresql-connector:${DOCKER_TAG}}
OUT=$(mktemp -d)
dc() { docker compose "$@"; }
cleanup() { dc down -v >/dev/null 2>&1; rm -rf "$OUT"; }
trap cleanup EXIT
FAIL=0
fail() { echo "FAIL: $*"; FAIL=1; }

dc up -d kafka postgres >/dev/null 2>&1 || { echo "FAIL: compose up"; exit 1; }
until [ "$(dc exec -T postgres psql -U postgres -d db -Atc 'select count(*) from rdf' 2>/dev/null)" = 3 ]; do sleep 2; done
sleep 3
# 6. The heartbeat table, by the script of the chart's Job, twice: the second run changes nothing.
mkdir -p "$OUT/chart/templates"
printf 'apiVersion: v2\nname: heartbeat\nversion: 0.1.0\n' > "$OUT/chart/Chart.yaml"
cp "$ROOT/helm/charts/kafka/templates/heartbeat-tables-job.yaml" "$OUT/chart/templates/"
helm template x "$OUT/chart" --set kafka.connect.heartbeatIntervalMs=5000,kafka.connect.heartbeatTable=debezium_heartbeat \
  --set externalRegistry4=r,clusterSvcName=postgres,db.svcPort=5432,db.dbUser=postgres,db.secretPostfix=s,db.scorpioDb=db \
  --set flink.db.name=db,flink.db.replicationUser=postgres,flink.db.writeUser=postgres | yq '.spec.template.spec.containers[0].args[0]' > "$OUT/job.sh" || fail "rendering the Job"
for run in 1 2; do
  dc exec -T -e PGHOST=localhost -e PGUSER=postgres -e PGPASSWORD=pw -e FLINK_PGUSER=postgres -e FLINK_PGPASSWORD=pw postgres bash < "$OUT/job.sh" || fail "the Job's script, run $run"
done
[ "$(dc exec -T postgres psql -U postgres -d db -Atc 'select count(*) from debezium_heartbeat')" = 1 ] || fail "the heartbeat table has not exactly one row"
dc up -d connect >/dev/null 2>&1
until dc exec -T connect curl -sf localhost:8083/connector-plugins >/dev/null 2>&1; do sleep 2; done

# The two connectors as kafkaConnector.yml renders them.
SNAPSHOT_MODE=${SNAPSHOT_MODE:-custom}
mode="\"snapshot.mode\":\"$SNAPSHOT_MODE\""
[ "$SNAPSHOT_MODE" = custom ] && mode="$mode,\"snapshot.mode.custom.name\":\"always_from_slot\""
# the heartbeat as the chart sets it, unless HEARTBEAT=off
[ "${HEARTBEAT:-on}" = on ] && mode="$mode,\"heartbeat.interval.ms\":\"5000\",\"heartbeat.action.query\":\"UPDATE public.debezium_heartbeat SET at = now() WHERE id = 1\",\"topic.heartbeat.prefix\":\"__debezium-heartbeat\""
common='"connector.class":"io.debezium.connector.postgresql.PostgresConnector","tasks.max":"1",'"$mode"',
 "database.hostname":"postgres","database.port":"5432","database.user":"postgres","database.password":"pw","database.dbname":"db",
 "plugin.name":"decoderbufs","producer.override.buffer.memory":"2097152","max.queue.size":"2048","max.batch.size":"512",
 "key.converter":"org.apache.kafka.connect.json.JsonConverter","value.converter":"org.apache.kafka.connect.json.JsonConverter",
 "key.converter.schemas.enable":"false","value.converter.schemas.enable":"false"'
entity="{\"name\":\"entity-table-connector\",\"config\":{$common,\"topic.prefix\":\"iff.ngsild\",\"table.include.list\":\"public.entity\$\"}}"
rdf="{\"name\":\"rdf-table-connector\",\"config\":{$common,\"topic.prefix\":\"iff\",\"table.include.list\":\"public.rdf\",\"slot.name\":\"rdf_slot\",
 \"transforms\":\"Reroute, unwrap\",\"transforms.Reroute.type\":\"io.debezium.transforms.ByLogicalTableRouter\",
 \"transforms.Reroute.topic.regex\":\"(.*)\\\\.public\\\\.(.*)\",\"transforms.Reroute.topic.replacement\":\"\$1.\$2\",
 \"transforms.unwrap.type\":\"io.debezium.transforms.ExtractNewRecordState\",\"transforms.unwrap.delete.tombstone.handling.mode\":\"drop\",
 \"transforms.Reroute.key.enforce.uniqueness\":\"false\"}}"
for c in "$entity" "$rdf"; do
  echo "$c" | dc exec -T connect curl -sf -o /dev/null -X POST -H 'Content-Type: application/json' --data @- \
    localhost:8083/connectors || fail "registering a connector"
done
completed() { dc logs connect 2>&1 | grep -c "Snapshot ended with SnapshotResult \[status=COMPLETED"; }
for _ in $(seq 1 120); do [ "$(completed)" -ge 2 ] && break; sleep 1; done
sleep 5

dc exec -T postgres psql -U postgres -d db -q <<'SQL'
INSERT INTO entity VALUES ('urn:a:3','{"@id":"urn:a:3","@type":["urn:T"]}','2026-01-02 00:00:00.5',NULL,NULL,'{urn:T}',NULL);
UPDATE entity SET entity = jsonb_set(entity, '{urn:x}', '"y"'), modifiedat = '2026-01-02 00:00:01' WHERE id = 'urn:a:1';
DELETE FROM entity WHERE id = 'urn:a:2';
INSERT INTO rdf VALUES ('<urn:s4>','<urn:p>','"o4"',0);
UPDATE rdf SET object = '"o1b"' WHERE subject = '<urn:s1>';
DELETE FROM rdf WHERE subject = '<urn:s2>';
SQL
sleep 15

# 5. Changes made while Connect is down.
end_of() { dc exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server kafka:9092 --topic "$1" | awk -F: '{print $3}'; }
from=$(end_of iff.ngsild.public.entity)
dc stop connect >/dev/null 2>&1
dc exec -T postgres psql -U postgres -d db -q <<'SQL'
DELETE FROM entity WHERE id = 'urn:a:3';
UPDATE entity SET entity = jsonb_set(entity, '{urn:x}', '"z1"') WHERE id = 'urn:a:1';
UPDATE entity SET entity = jsonb_set(entity, '{urn:x}', '"z2"') WHERE id = 'urn:a:1';
INSERT INTO entity VALUES ('urn:a:9','{"@id":"urn:a:9","@type":["urn:T"]}','2026-01-03 00:00:00',NULL,NULL,'{urn:T}',NULL);
DELETE FROM entity WHERE id = 'urn:a:9';
SQL
dc start connect >/dev/null 2>&1
until dc exec -T connect curl -sf localhost:8083/connector-plugins >/dev/null 2>&1; do sleep 2; done
for _ in $(seq 1 120); do [ "$(completed)" -ge 4 ] && break; sleep 1; done
sleep 10
# what came after the restart: op and row, in order
after=$(docker run --rm --network debezium-records_default edenhill/kcat:1.7.1 -b kafka:9092 -C -t iff.ngsild.public.entity -o "$from" -e -q -f '%s\n' |
  jq -r 'select(. != null) | .op + " " + ((.after // .before).id) + (if .after.entity then " " + (.after.entity | fromjson | .["urn:x"] // "" | tostring) else "" end)' | tr '\n' ';')
echo "after the restart: $after"
case "$after" in
  "d urn:a:3;u urn:a:1 z1;u urn:a:1 z2;c urn:a:9 ;d urn:a:9;r "*) ;;
  *) fail "the changes made while Connect was down did not arrive first, in their order (snapshot mode $SNAPSHOT_MODE)" ;;
esac

# 4. The lost slot.
dc stop connect >/dev/null 2>&1
dc exec -T postgres psql -U postgres -d db -q -c "select pg_drop_replication_slot('rdf_slot')" \
  -c "select pg_create_logical_replication_slot('rdf_slot', 'decoderbufs')" \
  -c "insert into rdf values ('<urn:s5>','<urn:p>','\"o5\"',0)" >/dev/null
dc start connect >/dev/null 2>&1
until dc exec -T connect curl -sf localhost:8083/connector-plugins >/dev/null 2>&1; do sleep 2; done
for _ in $(seq 1 120); do [ "$(completed)" -ge 6 ] && break; sleep 1; done
sleep 10

states=$(dc exec -T connect curl -s 'localhost:8083/connectors?expand=status' | jq -c '[to_entries[] | .value.status | .connector.state, .tasks[].state]')
[ "$states" = '["RUNNING","RUNNING","RUNNING","RUNNING"]' ] || fail "connectors and tasks: $states"

# 1. The topics.
topics=$(dc exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list | grep -v -E '^(__consumer_offsets|connect-(configs|offsets|status))$' | sort | tr '\n' ' ')
expected="iff.ngsild.public.entity iff.rdf "
[ "${HEARTBEAT:-on}" = on ] && expected="__debezium-heartbeat.iff __debezium-heartbeat.iff.ngsild $expected"
[ "$topics" = "$expected" ] || fail "topics: $topics"

# 2. The records: key, tombstone (-1) or value length, value with the per-run values masked.
MASK='walk(if type == "object" then with_entries(if (.key | IN("ts_ms","ts_us","ts_ns","lsn","txId","xmin","sequence","origin_lsn")) then .value = "*" else . end) else . end)'
for t in iff.ngsild.public.entity iff.rdf; do
  docker run --rm --network debezium-records_default edenhill/kcat:1.7.1 -b kafka:9092 -C -t $t -e -q -f '%k\t%S\t%s\n' |
    while IFS=$'\t' read -r k size v; do
      if [ "$size" -lt 0 ]; then echo "$k	tombstone"; else echo "$k	$(echo "$v" | jq -cS "$MASK")"; fi
    done > "$OUT/$t.jsonl"
  if [ "${1:-}" = --update ]; then
    cp "$OUT/$t.jsonl" "expected/$t.jsonl"
  elif ! diff "expected/$t.jsonl" "$OUT/$t.jsonl"; then
    fail "the records of $t differ from expected/$t.jsonl (< expected, > now)"
  fi
done

# 3. The log lines (three times per connector: the first snapshot, the one after the restart, the one after the lost slot).
log=$(dc logs connect 2>&1)
for c in entity-table-connector rdf-table-connector; do
  p=$(echo "$log" | grep "$c" | grep -c "Snapshot step 1 - Preparing")
  e=$(echo "$log" | grep "$c" | grep -c "Snapshot ended with SnapshotResult \[status=COMPLETED")
  if [ "$p" -lt 3 ] || [ "$e" -lt 3 ]; then
    fail "$c logged 'Snapshot step 1 - Preparing' $p and 'Snapshot ended with SnapshotResult [status=COMPLETED' $e times"
  fi
done
grep -q "urn:s5" "$OUT/iff.rdf.jsonl" || fail "the row written while the slot was lost did not reach iff.rdf"
# the heartbeat stays out of what the connectors publish
grep -l "debezium_heartbeat" "$OUT"/*.jsonl && fail "a heartbeat reached a topic of the platform"

dc logs connect > "${KEEP_LOG:-/dev/null}" 2>&1
[ $FAIL = 0 ] && echo "PASS" || echo "FAILED"
exit $FAIL
