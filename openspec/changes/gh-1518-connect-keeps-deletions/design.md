# Design

## Context

`snapshot.mode: always` is wanted for one reason: every start of a connector task publishes both tables completely, and the platform uses that as its refresh (`kafka-connect-restart`, `restart_connect.sh` after `make flink-deploy`, `shacl_resync.sh`, the watchdog's refresh check). What is not wanted is the side effect that streaming then begins at the snapshot.

Debezium's PostgreSQL connector decides that by one method of the snapshotter, `shouldStreamEventsStartingFromSnapshot()`. It is `true` for every built-in mode. With `false` and a stored position, the connector first streams from the slot up to the current position ("catch-up streaming"), then takes the snapshot, then streams on.

## Goals / Non-Goals

**Goals:** no change made while Connect is down is lost, deletions included; every start still publishes both tables; an upgrade needs no step.

**Non-Goals:** fewer snapshots (a deliberate snapshot without a restart is the other way below, and possible later); the loss when the slot itself is gone, as after a restore of the database from a backup.

## Decisions

### The way: a snapshotter of our own, not `when_needed` with a signal

Two ways were compared (#1518).

| | `always_from_slot` (own snapshotter) | `when_needed` + `execute-snapshot` signal |
|---|---|---|
| What a restart does | changes of the downtime from the slot, then a complete snapshot | changes of the downtime from the stored position; no snapshot |
| A deliberate snapshot | a restart, as today | a blocking snapshot by a signal in a Kafka topic |
| What changes | the connector image (one class, a build stage) and one line per connector | the connector config and signal topic; `kafka-connect-restart`, `restart_connect.sh`, `shacl_resync.sh` send a signal instead of restarting; the watchdog has to tell a restart from a refresh anew |
| Our code in the connector | 15 lines, inheriting from Debezium's `always` | none |
| Upgrade from today | the first start streams from the stored position, then snapshots: measured, see below | the first start streams from the stored position, no snapshot; a deployment that relies on the restart's snapshot (the resync) has to be changed in the same release |
| A slot or position that's gone | as today: a new slot, a snapshot, the time between lost | `when_needed` snapshots; the time between lost |
| A Debezium upgrade (#1445) | the class has to be rebuilt and retested against the new SPI | nothing of ours |
| Effort | about one day with the tests; two with the heartbeat found while implementing | about three days; four scripts, the watchdog, and the K8s suites of the resync and the deployment run on new code |

**Recommendation: `always_from_slot` for 1.0.** It changes what a restart passes on and nothing else, so the flows that are tested and in use keep their behaviour; the other way rewrites the refresh of the platform ten days before the freeze. `when_needed` with a signal stays the better design for later, since it also ends the many complete snapshots; it is a follow-up issue after 1.0.

The freeze on 28 December is not at risk with the recommended way.

### Measured with a prototype

The class as above, built against the jars of the platform's image and mounted into it, Kafka 3.9 and Postgres 16 with `pgoutput`. The table held `e1` … `e5`; while the task was down: `e1` set to 2, 3 and 4, `e2` deleted, `e6` created and deleted.

| Restart | What arrived after it, in this order |
|---|---|
| the failed task, after an outage of the database | `e1=2`, `e1=3`, `e1=4`, `e2` deleted, `e6` created and deleted; then the snapshot `e3 e4 e5 e1=4`; then the change after the restart |
| the worker | the same |

With `always`, under the same conditions, only the snapshot arrived. The snapshot comes last, so the last record of each row is its current state, whatever came before.

### Build

A stage of `DebeziumPostgresConnector/Dockerfile` compiles the class with a JDK against the Debezium jars of the plugin stage and puts the jar beside them, with its `META-INF/services` entry. The JDK is in the build stage only.

### The heartbeat

Found while implementing, with the container test: the catch-up ends only when a change at or past the position it had at the start arrives for that database (Debezium's `processMessages` waits for it). A restart in a quiet database therefore took no snapshot. The knowledge's database is quiet most of the time, so a refresh would have waited for the next change of the knowledge.

Measured in the container test with the platform's image:

| Heartbeat | Snapshot after a restart in a quiet database |
|---|---|
| none | never (waited until the end of the test) |
| `heartbeat.action.query` with `pg_logical_emit_message` | never |
| `heartbeat.action.query` updating one row of a table, every 5 s | within seconds, after the changes of the downtime |

The row update works because `decoderbufs`, the platform's decoder, decodes the changes of every table of the database, and Debezium moves its position on with them before it filters by `table.include.list`. With `pgoutput` and a filtered publication the table would have to be in the publication; the platform doesn't use that.

- The table: `public.debezium_heartbeat (id int primary key, at timestamptz)`, one row, in Scorpio's database (`db.scorpioDb`) and in the knowledge's (`flink.db.name`). Both belong to `db.dbUser`, the entity connector's own user; the knowledge connector's user gets `SELECT, UPDATE` on it.
- The Job: a helm hook (`post-install`, `post-upgrade`) of the kafka release, in the database's own Spilo image. In Scorpio's database it works as its owner `db.dbUser`; in the knowledge's database as `flink.db.writeUser`, which creates the tables there, since PostgreSQL 15 lets only the owner of `public`, or who was granted it, create tables in it. Both passwords come from their Secrets, as environment variables only. It waits up to ten minutes for the database, creates what is missing (`CREATE TABLE IF NOT EXISTS`, `INSERT … ON CONFLICT DO NOTHING`, `GRANT`), and fails the release when it can't. The container test runs its rendered script twice.
- A missing table, measured: the task stays `RUNNING`, logs `Could not execute heartbeat action (Error: 42P01)` every 5 s and goes on passing on changes; only the snapshot after a restart in a quiet database waits. The watchdog reads that error from the Connect log of the last three minutes and raises `ConnectorState` as critical for the connector, naming the heartbeat and the Job.
- The heartbeat records go to `__debezium-heartbeat.iff` and `__debezium-heartbeat.iff.ngsild`, declared as KafkaTopics with a retention of one hour (resources `debezium-heartbeat.iff` and `debezium-heartbeat.iff.ngsild`: a resource name can't begin with an underscore, so the topic's name is in `spec.topicName`). Nothing reads them. They write no snapshot lines, so the watchdog's refresh check and the restarter don't take them for a refresh.
- Cost: one update of one row every 5 s per database.

## Risks / Trade-offs

- [Records of the downtime come twice: once from the slot, once in the snapshot] → the bridges and the views take repeated records; the history keeps one row per time stamp.
- [A long downtime leaves much to replay before the snapshot] → bounded by what the slot kept, which it keeps today too; the watchdog's refresh check sees the snapshot when it completes.
- [Debezium changes the SPI] → a unit test in the image build and the K8s test fail; #1445 has to rebuild it.

## Migration Plan

None: the first start after the upgrade streams from the stored position. Rollback: `snapshot.mode: always` again.
