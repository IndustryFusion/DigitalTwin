# Tasks

Unit tests run in `Build`: shacl2flink's `pytest` (files under `semantic-model/shacl2flink/tests/`), the SQL tests (`tests/sql-tests`), and `test/bats-unit`. End-to-end paths:
- the K8s e2e shards: `flink` (`test-shacl-flink-e2e`, `test-core-sql-services`), `flink-deploy` (`test-shacl-flink-deploy`, `test/bats/test-jobs/platform-watchdog.bats` with the validation deployed), and `flink-throughput` (`test-shacl-flink-throughput/profile.bats`, the scorpio end-to-end suite `test-shacl-flink-scorpio-e2e`, `test-shacl-flink-throughput/load.bats`);
- the nightly K8s test (`k8s-tests.yaml`).

A task marked "unit only" has no end-to-end path, for the reason given.

## 1. Job settings

- [x] 1.1 RocksDB settings: 4 mb write buffer, bloom filter, `SPINNING_DISK_OPTIMIZED_HIGH_MEM`, incremental checkpoints, one checkpoint transfer thread; `flink.checkpointInterval` 30 s. Verified by:
  - unit: `tests/test_utils.py` (`test_create_statementmap`, `test_backend_from_values_renders_rocksdb_as_before`);
  - end-to-end: the `flink` and `flink-deploy` shards deploy the default RocksDB statementset and pass.

  (Scenario "The default statementset".)
- [x] 1.2 The checkpoint interval only when built with checkpointing. Unit only: CI never deploys a validation built with checkpointing. Verified by `tests/test_utils.py` (`test_backend_from_values_renders_rocksdb_as_before`, with and without checkpointing). (Scenario "Built with checkpointing".)
- [x] 1.3 TaskManager on glibc malloc (`DISABLE_JEMALLOC`, `MALLOC_ARENA_MAX` 2) in the Flink chart. No spec scenario: no existing test covers it. Verified by review of the rendered chart.
- [x] 1.4 Mini-batch (500 ms, 1000) with ONE_PHASE aggregation. Verified by:
  - unit: `tests/test_utils.py` (`test_create_statementmap`); the SQL tests match the SQLite oracle;
  - end-to-end: `test-shacl-flink-e2e` in the `flink` shard and the scorpio end-to-end suite in the `flink-throughput` shard, both with mini-batch on.

  (Requirement "Mini-batch with one-phase aggregation", both scenarios.)
- [x] 1.5 Sub-plan reuse by digest; the views output their rowtime as `CAST(ts AS TIMESTAMP(3))`. Verified by:
  - unit: `tests/test_utils.py` (`test_create_statementmap`, `test_create_yaml_view_materializes_rowtime`);
  - end-to-end: the `flink`, `flink-deploy` and `flink-throughput` shards deploy the e2e package with reuse on, and the job runs.

  (Requirement "Sub-plans of equal digest are shared", both scenarios.)
- [x] 1.6 Verdicts right after a job start: `table.exec.source.cdc-events-duplicate` true, and `debezium.database.server.name` per CDC source. Verified by:
  - unit: `tests/test_utils.py` (`test_cdc_sources_keep_their_mini_batch_assigner`, `test_create_statementmap`), `tests/test_create_ngsild_tables.py` (`test_cdc_sources_have_distinct_debezium_names`);
  - end-to-end: the `flink-throughput` shard, whose target deploys and at once runs `profile.bats` and the scorpio end-to-end suite, so its first alerts fall into the start window.

  (Requirement "Verdicts right after a job start", both scenarios.)
- [x] 1.7 No idle sources: `table.exec.source.idle-timeout` 0 ms, the helm value `flink.idleTimeout` removed. Verified by:
  - unit: `tests/test_utils.py` (`test_sources_never_go_idle_under_mini_batch`, `test_create_statementmap`);
  - end-to-end: the scorpio end-to-end suite's "a node shape on a relationship's object alerts on the owner through scorpio and alerta", in the `flink-throughput` shard.

  (Requirement "No idle sources", both scenarios.)
- [x] 1.8 `load.bats`: the violation after the load must reach `iff.alerts.bulk` within 60 s after the backlog was read (`ALERT_TIMEOUT` 60 instead of 120). Verified by a passing run of the `flink-throughput` shard. (Scenarios "Right after a job start", "A node check over a quiet topic" and "The load".)

## 2. The views

- [x] 2.1 `attributes_view` and `entities_view` as a top-1 Rank (`eventTime DESC, ts DESC, offset DESC`; `ts DESC, offset DESC`) in the generator, the SQLite oracle and the sql-core chart. Verified by:
  - unit: `tests/test_attribute_dedup_semantics.py` (`test_the_views_are_a_rank_not_a_rowtime_deduplicate`);
  - end-to-end: the scorpio end-to-end suite's "an entity created in scorpio raises an alert, and deleting it clears the alert".

  (Scenario "The last record of a burst".)
- [x] 2.2 The order of the latest row: the Kafka `offset` as a `BIGINT METADATA VIRTUAL` column of the attributes and entities tables (Flink only; SQLite orders by its rowid) and the last sort key of both views; the oracle's attributes view orders by the write time before the rowid. Verified by:
  - unit: `tests/test_attribute_dedup_semantics.py` (`test_the_view_orders_by_the_event_time_then_the_write_time_then_the_offset`, `test_the_oracle_orders_as_the_view`, `test_entities_view_orders_by_ts_then_the_offset`, `test_the_attributes_table_reads_the_kafka_offset`, `test_the_entities_table_reads_the_kafka_offset`), `tests/test_utils.py` (`test_create_sql_table`, `test_create_yaml_view_materializes_rowtime`), `tests/test_state_pins_and_chart_drift.py` (`test_chart_attributes_view_matches_generator_ordering`, `test_chart_attributes_table_reads_the_offset`);
  - end-to-end: `test-shacl-flink-e2e`'s "an attribute deleted and recreated at the same timestamp comes back" in the `flink` and `flink-ladder` shards, which writes the value, its delete and its re-creation with the same timestamp.

  Unit only for "Two writes with the same event time" with different write times, "Two writes of an entity with the same timestamp" and "An older observation arrives late": no end-to-end test writes them; the chart check is a text comparison. (Requirement "The order of the latest row", all scenarios.)
- [x] 2.3 Live-only views: `AND COALESCE(deleted, false) = false` after `rownum = 1` in the generator, the SQLite oracle and the sql-core chart; the ladder's alert statement documents the close by tombstone. Verified by:
  - unit: `tests/test_delete_semantics.py` (`test_views_are_live_only`, `test_chart_attributes_view_is_live_only`, the count tests), `tests/test_sparql_ladder.py`, the SQL tests;
  - end-to-end: the scorpio end-to-end suite's "an entity created in scorpio raises an alert, and deleting it clears the alert", "deleting the entity a relationship points at alerts, and restoring it clears" and "an entity deleted in scorpio and created again alerts a second time".

  (Scenarios "A deleted attribute", "A deleted entity closes its alerts" and "An entity deleted and created again".)
- [x] 2.4 Entity churn frees state. Unit only: no existing test measures the state size; `load.bats` deletes its entities but asserts no size. Verified by `tests/test_delete_semantics.py` (`test_views_are_live_only`: a delete reaches the joins as a withdrawal). (Scenario "Entity churn".)

## 3. No state TTL

- [x] 3.1 No `table.exec.state.ttl`, no `STATE_TTL` hints in the generator and the sql-core chart; `flink.viewTtl`, `flink.shaclTtl` and the generator's TTL settings removed. Unit only: the end-to-end suites deploy the package but assert no settings. Verified by `tests/test_state_pins_and_chart_drift.py` (`test_property_bases_carry_no_state_ttl_hint`, `test_the_statementset_sets_no_state_ttl`, `test_the_chart_carries_no_state_ttl_hint`), `tests/test_delete_semantics.py` (`test_the_views_and_the_job_set_no_state_ttl`), `tests/test_lib_sparql_to_sql.py`, `tests/test_sparql_ladder.py`. (Requirement "No state TTL".)
- [x] 3.2 The Kafka Connect restarter without a state TTL restarts no pod periodically, but restarts Kafka Connect when the validation job (`iff/shacl-validation`, read from Flink over `/dev/tcp`) emptied its state by a start, a failover or a JobManager restart without a checkpoint more than 60 s (`JOB_AFTER_CONNECT_GRACE`) after the newest Connect pod was created, runs with all its tasks and was emptied at least 60 s ago (`JOB_SETTLE`), or when a KafkaConnector of the validation or a task is `FAILED` or `UNASSIGNED` and the newest pod is older than 300 s (`CONNECT_SETTLE`); when Flink does not answer it restarts nothing for the job; with a state TTL it restarts every half TTL as before. Its Role gets `get` on `kafkaconnectors`; its header comment describes both modes. Unit only: no end-to-end test runs the restarter's CronJob. Verified by `test/bats-unit/connect-restarter-derives-ttl.bats` ("without a state ttl a job started after the newest Connect pod restarts kafka-connect", "without a state ttl a job older than the newest Connect pod restarts nothing", "without a state ttl a job started within the grace after the Connect pod restarts nothing", "without a state ttl a job just started or not running all its tasks is waited for", "without a state ttl a job that is not RUNNING is not judged", "without a state ttl a failover without a checkpoint restarts kafka-connect", "without a state ttl a failover restored from a checkpoint restarts nothing", "without a state ttl a JobManager restart without a checkpoint restarts kafka-connect", "without a state ttl and without Flink nothing is restarted", "without a state ttl a FAILED connector restarts kafka-connect, also without Flink", "without a state ttl an UNASSIGNED connector restarts kafka-connect", "without a state ttl a failed connector of a young Connect pod is left to start", "without a state ttl unreadable or missing Connect pods restart nothing", "with a state ttl neither a new job nor a failed connector restarts a young pod", and the existing tests with a TTL). (Requirements "Periodic re-snapshot only with a state TTL", "Re-snapshot after the validation state was emptied" and "Restart of a connector that does not run", all scenarios.)
- [x] 3.3 The resync without a replacement asked for runs as a fresh replacement when the deployed statementset sets no state TTL, says so before the first step, and names `make shacl-resync REPLACE=fresh` after a failure; with a state TTL it keeps the job; `REPLACE=package` is unchanged. Verified by:
  - unit: `test/bats-unit/shacl-resync.bats` ("a statementset without a state ttl: without a replacement asked for, the job is replaced by a fresh one", "a statementset without a state ttl: a failure after the stop names the fresh resync", "a statementset with a state ttl: without a replacement the job is kept", "a statementset without a state ttl: a replacement by a new package stays one", and the existing tests);
  - end-to-end: `test-shacl-flink-resync` round 1 in the `flink` shard ("round 1: make shacl-resync on a statementset without a state ttl replaces the job, …", "round 1: the alerts after the resync are those of the constraints violated now").

  (Requirement "One command for the resync" of `shacl2flink/alert-resync`, all scenarios; "Without replacing the job" unit only: CI deploys no statementset with a state TTL.)

## 4. Platform watchdog

- [x] 4.1 Without a state TTL in a readable statementset: no inconsistency, no late refresh, no observing anew after a long span; rebuilding as a warning that advises restarting Kafka Connect. Verified by:
  - unit: `test/bats-unit/platform-watchdog-alerts.bats` ("without a state ttl no window closes: long after the last refresh it is consistent", "without a state ttl an emptied state is rebuilding until a refresh, never inconsistent"; the existing tests with a TTL unchanged);
  - end-to-end: `test/bats/test-jobs/platform-watchdog.bats` in the `flink-deploy` shard, against the deployed validation without a TTL: `ValidationConsistency` normal or warning, never critical.

  (Scenarios "No state TTL", "Rebuilding without a state TTL", "The refresh comes without a state TTL", "No late refresh without a state TTL", and the TTL-qualified scenarios of the modified requirements.)
- [x] 4.2 "Flink answers again without a state TTL": follows from the placeholder TTL and is kept by decision. No existing unit or end-to-end test; verified by review of the gap limit in the watchdog.
- [x] 4.3 Without a state TTL the texts of the rebuilding and not-assessed warnings name the restarter's event-driven restart, and the `ConnectorState` and `ConnectPods` alerts name no TTL (no "state TTL (3153600000s)"); with a TTL they keep it. Unit only: no end-to-end test fails a connector or stops the Connect pods. Verified by `test/bats-unit/platform-watchdog-alerts.bats` ("without a state ttl the connector and Connect pod alerts quote no ttl and name the restarter's trigger", "with a state ttl the connector and Connect pod alerts keep the ttl", "without a state ttl an emptied state is rebuilding until a refresh, never inconsistent"). (Requirements "Connector state" and "Kafka Connect pods", scenarios "A failed task without a state TTL" and "No running pod without a state TTL"; scenario "Rebuilding without a state TTL".)

## 5. High-throughput profile

- [x] 5.1 The environments `highthroughput` and `highthroughput-ci` in both helmfiles, their value files, the new values in `values.yaml.gotmpl`, the Flink chart templated on them. Verified by:
  - unit: `test/bats-unit/highthroughput-profile.bats` ("the profile is HashMap with one slot, …", "both helmfiles know the profile's environments, …", "highthroughput renders one slot per TaskManager, …", "highthroughput-ci sizes the TaskManagers for a hosted runner");
  - end-to-end: `profile.bats` in the `flink-throughput` shard (all tests).

  (Requirements "The profile's environments", "The profile's values" and "The profile sized for a hosted runner", all scenarios.)
- [x] 5.2 The default profile unchanged, maximum parallelism 4. Verified by:
  - unit: `test/bats-unit/highthroughput-profile.bats` ("the default environment renders the Flink cluster for RocksDB, as before"), `tests/test_utils.py` (`test_backend_from_values_renders_rocksdb_as_before`);
  - end-to-end: every shard but `flink-throughput` installs with `default` and passes its suites.

  (Requirements "The maximum parallelism follows the validation's parallelism", "The default profile is unchanged" and "The default statementset is that of a RocksDB build", scenarios "The default parallelism", "The default render" and "The default statementset".)
- [x] 5.3 The state backend chosen at render time, the validation's own parallelism. Verified by:
  - unit: `tests/test_utils.py` (`test_backend_from_values_renders_hashmap_without_rocksdb_options`, `test_backend_from_values_block_is_a_helm_if_else`, `test_no_rocksdb_has_no_backend_block`, `test_statementset_parallelism_is_a_parameter`, `test_dump_statementmap_without_marker_is_plain_yaml`);
  - end-to-end: one build deploys as RocksDB in the `flink` shard and as HashMap in the `flink-throughput` shard (`profile.bats`).

  (Scenario "The same package, two profiles".)
- [x] 5.4 `install-platform.sh -e`. Verified by:
  - unit: `test/bats-unit/highthroughput-profile.bats` ("install-platform.sh refuses an unknown helmfile environment and names the known ones", "install-platform.sh takes the profile from HELMFILE_ENVIRONMENT when -e is not given"); unit only for these two: no end-to-end run passes an unknown name or the variable alone;
  - end-to-end for "Install without a profile": the nightly K8s test installs without `-e` and without the variable. No unit test covers that case.

  (Requirement "Installing with a profile", both scenarios; scenario "Install without a profile".)
- [x] 5.5 The throughput smoke test and its record source `tools/inject_attributes.py`. Verified by:
  - unit: `tests/test_inject_attributes.py`;
  - end-to-end: `load.bats` with the bound of 1.8, and the scorpio end-to-end suite in the `flink-throughput` shard.

  (Requirement "The profile keeps up with sustained traffic", both scenarios.)
- [x] 5.6 Documentation: "High-throughput profile" in `helm/README.md` (values, deploying, switching, sizing the heap, when not to use it, the shard), `semantic-model/shacl2flink/README.md`, the old TTL comments replaced; both READMEs say that history aggregates and the ladder over the history grow without bound on both backends until a time horizon is added. No spec scenario. Verified by review.

## 6. CI

- [x] 6.1 `flink-throughput` in `.github/scripts/e2e-shards.sh` and its path selection. Verified by:
  - unit: `test/bats-unit/e2e-shards.bats` ("the profile's own files run the throughput shard, and only it", "a Flink chart change runs the throughput shard too, a shared file does not", "the helmfiles, the shared values and the shacl2flink Makefile run the throughput shard too", "--all selects every shard regardless of the paths", and the existing shared-file tests);
  - end-to-end: the K8s e2e run of this change's pull request selects the shards the tests predict.

  (Requirements "Changed paths select the shards" and "Paths that select the throughput shard", all scenarios, among them "The helmfile or the shared helm values", "A change to the files that render the profile" and "A change to the validation's helmfile or the shacl2flink Makefile".)
- [x] 6.2 `k8s-e2e.yaml` (`PLATFORM_PROFILE`, the install with `-e`, `HELMFILE_ENVIRONMENT` for the shacl2flink step, `make test-flink-throughput-e2e`), the `Makefile` target, and `build.yaml` (helmfile 0.149 as `RENDER_HELMFILE`, the shell check of the throughput suites). Verified by:
  - unit: `test/bats-unit/e2e-shards.bats` ("the throughput shard installs and deploys with the CI-sized profile and runs its target");
  - end-to-end: a passing run of the `flink-throughput` shard, and `Build` running `test/bats-unit/highthroughput-profile.bats`.

  (Requirements "The high-throughput profile shard" and "The profile tested in Build", all scenarios.)

## 7. Verification

- [ ] 7.1 All shacl2flink unit and SQL tests, `test/bats-unit`, the K8s e2e shards this change selects, and the next nightly pass. Verified by the CI runs.
- [x] 7.2 Report each scenario of the delta specs against the implementation in the pull request. Verified by review.
