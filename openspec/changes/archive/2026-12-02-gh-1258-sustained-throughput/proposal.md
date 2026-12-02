# Proposal

Issue: #1258

It also settles issue #1256, which the archive commit closes, and is related to #1152 and #1234.

## Why

The SHACL validation job falls behind at a few dozen attribute changes per second on a large OPC UA demo package (hundreds of entity types), while a stream processor should keep up with sustained traffic. Its state handling costs throughput and correctness:

- RocksDB runs with a 64 kb write buffer. Writes stall on fsync every few hundred records, and the joins wait on the state backend instead of the CPU.
- Every attribute update reaches the joins as the withdrawal of the old row and the addition of the new one. That multiplies the work per input and makes alerts flap (#1234).
- The state expires after a TTL. That needs a per-table pin for every input that must not expire, a global TTL, and a Kafka Connect re-snapshot every half TTL, which pushes every unchanged knowledge row through the pinned joins again (#1152).
- A deleted entity's rows stay in every join and aggregate, so deletes free no state.
- Both postgres-cdc sources run Debezium under the same name, so no verdict comes for about 110 s after every job start (#1256).

## What Changes

- **State backend defaults.** RocksDB with a 4 mb write buffer, incremental checkpoints and one checkpoint transfer thread; a default checkpoint interval of 30 s where checkpointing is built in; the TaskManagers on glibc malloc with two arenas instead of jemalloc.
- **Mini-batch.** Mini-batch with 500 ms latency and 1000 records, and one-phase aggregation, so the update pairs fold before the joins.
- **The views as a top-1 Rank.** The attributes and entities views keep the latest row per key as a top-1 Rank (event time, then write time, then Kafka offset; write time, then Kafka offset) instead of a rowtime Deduplicate, whose mini-batch bundle waits for the next record on the same topic.
- **Live-only views.** Deleted rows are filtered right after the latest row is chosen. A delete then reaches every join and aggregate as a withdrawal and frees its state, and a deleted entity's alerts close by a tombstone in `iff.alerts.bulk`. The topics and the history keep the `deleted` flag.
- **No state TTL.** No global TTL, no per-table pins, no TTL helm values for views and validation. Without a state TTL, the Kafka Connect restarter restarts no pod periodically; it restarts Kafka Connect, which re-snapshots, only when the validation job emptied its state (a start, a failover or a JobManager restart without a checkpoint) after the newest Connect pod was created, or a connector of the validation is FAILED or UNASSIGNED. The platform watchdog raises no inconsistency and reports no late refresh for it; an emptied state is still reported as rebuilding until one complete refresh.
- **The resync replaces the job without a state TTL.** Without a state TTL, Flink's aggregates and deduplications drop a result equal to the one they emitted, so a re-snapshot under the running job brings no closed alert back. `make shacl-resync` without `REPLACE` therefore runs as `REPLACE=fresh` when the deployed statementset sets no state TTL, and says so.
- **Sub-plan reuse by digest**, on by default. The views output their write time as a plain timestamp, since a time attribute in a merged sub-plan crashes the planner.
- **Verdicts without delay.** The CDC sources keep their mini-batch assigner (`table.exec.source.cdc-events-duplicate`), each CDC source gets its own Debezium server name (#1256), and no source goes idle (`table.exec.source.idle-timeout` 0 ms).
- **An opt-in high-throughput profile.** The helmfile environments `highthroughput` (HashMap state backend, one slot per TaskManager, parallelism 2, full checkpoints every 60 s) and `highthroughput-ci` (the same, sized for a GitHub-hosted runner); `install-platform.sh -e <environment>`; the documentation with the heap sizing rule. RocksDB stays the default, and without a profile the platform installs as before.
- **A K8s e2e shard `flink-throughput`.** It installs with `highthroughput-ci`, checks the profile, runs the scorpio end-to-end suite and a throughput smoke test of 400 records/s.

## Capabilities

### New Capabilities

- `shacl2flink/validation-state`: how the validation job keeps and frees its state: backend settings, mini-batch, the latest-row views, live-only views, no state TTL, sub-plan reuse, and verdicts without delay after a change or a job start.
- `helm/high-throughput-profile`: the opt-in profile, how to install with it, what it guarantees, and the unchanged default.

### Modified Capabilities

- `helm/platform-watchdog`: the TTL-based judgements (inconsistency, late refresh, observing anew after a gap, rebuilding into inconsistency) apply only to a statementset that sets a state TTL; without one, the texts of the rebuilding warning and of the `ConnectorState` and `ConnectPods` alerts name no TTL and describe the restarter's event-driven restart.
- `ci/pull-request-tests`: the `flink-throughput` shard and its path selection (its own files, the Flink chart, the helmfiles, the shared helm values and the shacl2flink Makefile); shards that run for their own files are not selected by other shared paths.
- `shacl2flink/alert-resync`: without a replacement asked for, the resync replaces the job with a fresh one when the deployed statementset sets no state TTL. Its other requirements stay: it triggers its own re-snapshot, and the periodic restart it must not suspend still runs; without a state TTL that restart acts only after a job start or on a connector that does not run.

## Out of Scope

- Removing the now redundant `deleted` predicates downstream of the live-only views.
- A bound on the state of aggregates over the attribute history, of the ladder over the history, and of the one deduplication row per key ever seen. They grow without a TTL, on RocksDB as on HashMap (see design, risks); a separate change adds a time horizon.
- Moving to Flink 2.x. The top-1 Rank views lose retractions there and must be revisited first.
- Making the high-throughput profile the default.
- The shared-join and further throughput work beyond this step.

## Impact

- **shacl2flink:** the generator (`lib/utils.py`, `lib/configs.py`, `create_core_tables.py`, `create_ngsild_tables.py`, `create_rdf_table.py`, `create_sql_checks_from_shacl.py`, `lib/shacl_properties_to_sql.py`, `lib/sparql_to_sql.py`, `lib/sparql_ladder*.py`), `shacl_resync.sh`, the `Makefile` target `test-flink-throughput-e2e`, a record source `tools/inject_attributes.py`, the README.
- **helm:** `values.yaml.gotmpl` (new `flink.stateBackend`, `flink.validationParallelism`, `flink.taskmanager.*`; `flink.viewTtl`, `flink.shaclTtl` and `flink.idleTimeout` removed; `flink.checkpointInterval` 30 s), the environments in `helmfile.yaml` and `helmfile-shacl.yaml` and their files, the Flink chart, the sql-core chart's views, the Kafka Connect restarter, the platform watchdog, the README.
- **test and CI:** `test/install-platform.sh -e`, `.github/scripts/e2e-shards.sh`, `k8s-e2e.yaml`, `build.yaml` (helmfile for render tests), bats unit tests.
- **Operations:** a validation without a state TTL is no longer refreshed periodically. After a state lost without a checkpoint, the restarter restarts Kafka Connect at one of its next runs; `make restart-connect` does it at once, as the watchdog's warning says. The restarter reads the Flink REST API and the KafkaConnectors. A deploy after this change replaces a running validation once, since its fingerprint changes.
- **Contracts between components:** none change. Topics, their keys and the alert format stay; a deleted entity's alerts close by a tombstone in `iff.alerts.bulk`, which Core Services already reads as ok.
