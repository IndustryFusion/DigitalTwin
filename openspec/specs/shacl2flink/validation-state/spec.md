# shacl2flink/validation-state Specification

## Purpose
Defines how the SHACL validation job keeps and frees its state, so that it keeps up with sustained attribute traffic, gives a verdict within a minute of a change, also right after a job start, and holds no state for deleted entities and attributes: the state backend settings, mini-batch processing, the latest-row views, the absence of a state TTL, sub-plan reuse and the change data capture sources.

## Requirements

### Requirement: RocksDB settings of the validation job
With the RocksDB state backend, the validation statementset SHALL set a write buffer of 4 mb, the bloom filter, the predefined options for spinning disks with high memory, incremental checkpoints and one checkpoint transfer thread. It SHALL set a checkpoint interval only when the validation is built with checkpointing, then the helm value `flink.checkpointInterval`, which is 30 s by default.

#### Scenario: The default statementset
- **WHEN** the validation is built and rendered with the default helm values and without checkpointing
- **THEN** its statementset sets the RocksDB state backend with a 4 mb write buffer, the bloom filter, the predefined options `SPINNING_DISK_OPTIMIZED_HIGH_MEM`, incremental checkpoints and one checkpoint transfer thread, and no checkpoint interval

#### Scenario: Built with checkpointing
- **WHEN** the validation is built with checkpointing and rendered with the default helm values
- **THEN** its statementset sets a checkpoint interval of 30 s besides the same RocksDB settings

### Requirement: Mini-batch with one-phase aggregation
The validation statementset SHALL process in mini-batches with an allowed latency of 100 ms and a size of 1000 records, and SHALL aggregate in one phase, without local pre-aggregation.

#### Scenario: The settings
- **WHEN** the validation statementset is generated
- **THEN** it enables mini-batch with size 1000 and sets the aggregation phase strategy to one phase, and rendered with the default values it has an allow-latency of 100 ms

### Requirement: An update is folded within a batch
An attribute update reaches the joins as the withdrawal of the old row and the addition of the new one; the two SHALL be folded before the joins and aggregates when they fall into one batch. A batch that ends between them, by its size or its time, writes a verdict that is corrected with a later batch ("The last record of a verdict counts").

#### Scenario: The verdicts are those without mini-batch
- **WHEN** the end-to-end suites of the validation run against a job with mini-batch on
- **THEN** every alert they expect is raised and cleared as with mini-batch off, and the SQL tests give the same results as the SQLite oracle

### Requirement: The timing of the validation is set in the chart
The allowed latency of the mini-batches, and the time the job holds a record at most before it hands it to its next operator, SHALL be values of the platform's chart.

#### Scenario: An environment with another latency
- **WHEN** the chart's value for the latency is set to 500 ms in an environment
- **THEN** the rendered statementset has an allow-latency of 500 ms, without a new build of the package

#### Scenario: The time a record is held
- **WHEN** the validation is rendered with the default values, and once with the value set to 100 ms
- **THEN** the statementset hands every record on at once, and holds a record for at most 100 ms

### Requirement: The latest row per key without waiting for the next record
The attributes view and the entities view SHALL keep the latest row per key as a top-1 rank, not as a deduplication on a single event-time column, so that a row is emitted when it is processed and not held until a later record on the same topic.

#### Scenario: The last record of a burst
- **WHEN** an entity is deleted and nothing else is written to the entities or attributes topics afterwards
- **THEN** the alerts of that entity close without a further record on those topics

### Requirement: The order of the latest row
The attributes view SHALL order by the event time (the observation time, else the write time), then the write time, then the Kafka offset, the later first. The entities view SHALL order by the write time, then the Kafka offset. The views SHALL NOT output the offset. The SQLite oracle SHALL order the same way, by its insertion order for the offset, and the sql-core chart's attributes view as the generated one.

#### Scenario: Two writes with the same event time
- **WHEN** two records of one attribute carry the same observation time and are written one after the other
- **THEN** the attributes view holds the one written later

#### Scenario: A delete and a re-creation with the same timestamps
- **WHEN** a record of an attribute, its delete and its re-creation carry the same observation time and the same Kafka timestamp, and are written in this order
- **THEN** the attributes view holds no row for the attribute after the delete, and the re-created one after the re-creation

#### Scenario: Two writes of an entity with the same timestamp
- **WHEN** two records of one entity carry the same Kafka timestamp and are written one after the other
- **THEN** the entities view holds the one written later

#### Scenario: An older observation arrives late
- **WHEN** a record of an attribute arrives whose observation time is older than that of the row the view holds
- **THEN** the view keeps the row with the newer observation time

#### Scenario: The chart mirrors the generator
- **WHEN** the attributes view of the sql-core chart is compared with the generated one
- **THEN** both order by the event time, the write time and the Kafka offset, and the chart's attributes table reads the offset as a metadata column as the generated one does

### Requirement: Live-only views
The attributes view and the entities view SHALL hold only rows that are not deleted, filtered after the latest row per key is chosen, so that a delete reaches every downstream join and aggregate as the withdrawal of the live row. The topics SHALL keep the deleted rows with their `deleted` flag. A deleted entity's alerts SHALL close by a tombstone in the alerts sink. The SQLite oracle and the sql-core chart SHALL filter the same way.

#### Scenario: A deleted attribute
- **WHEN** an attribute is deleted
- **THEN** it leaves the attributes view, and every count and check over it no longer sees it

#### Scenario: A deleted entity closes its alerts
- **WHEN** an entity with an open SHACL alert is deleted
- **THEN** Alerta closes the alert

#### Scenario: An entity deleted and created again
- **WHEN** an entity is deleted and then created again with the same id and a violation
- **THEN** its alert is raised again

#### Scenario: Entity churn
- **WHEN** entities are created and deleted repeatedly
- **THEN** each delete reaches the joins and aggregates as the withdrawal of the entity's live row, so their state does not grow with the deleted entities: only one deduplication row per key ever seen stays

### Requirement: No state TTL
The validation statementset SHALL set no state time-to-live, and no generated statement, view or table of the validation or of the sql-core chart SHALL carry a per-table state time-to-live hint. The helm values SHALL hold no separate time-to-live for the views or for the validation.

#### Scenario: The generated package
- **WHEN** a package is compiled and the shacl and sql-core charts are rendered
- **THEN** no statementset sets a state time-to-live and no SQL carries a state time-to-live hint

### Requirement: Periodic re-snapshot only with a state TTL
For a deployed validation statementset that sets a state time-to-live, the Kafka Connect restarter SHALL restart Kafka Connect as before, every half of that time-to-live, and when it cannot read the statementset it SHALL fall back to the helm value `flink.ttl`; it SHALL then restart on no other condition. When the deployed statementset sets no state time-to-live, it SHALL restart no pod periodically.

#### Scenario: A statementset with a state TTL
- **WHEN** the restarter runs while the deployed statementset sets a state time-to-live and the Connect pods are older than half of it
- **THEN** it restarts the Connect pods

#### Scenario: A statementset with a state TTL and young pods
- **WHEN** the restarter runs while the deployed statementset sets a state time-to-live, the Connect pods are younger than half of it, the job started after them, and a connector is `FAILED`
- **THEN** it deletes no pod

### Requirement: Re-snapshot after the validation state was emptied
Without a state time-to-live, the restarter SHALL restart the Kafka Connect pods, which re-snapshots from the database, when the RUNNING job `iff/shacl-validation` emptied its state without restoring a checkpoint more than 60 s after the newest Connect pod was created, runs with all its tasks, and was emptied at least 60 s ago. When Flink does not answer, it SHALL say so and restart nothing for the job.

#### Scenario: A job started after the newest Connect pod
- **WHEN** the restarter runs without a state time-to-live, and the validation job started without a checkpoint more than 60 s after the newest Connect pod was created, runs with all its tasks and started more than 60 s ago
- **THEN** it restarts the Connect pods

#### Scenario: A job older than the newest Connect pod
- **WHEN** the restarter runs without a state time-to-live, the validation job started before the newest Connect pod was created, and every connector runs
- **THEN** it deletes no pod and exits with status 0

#### Scenario: A failover without a checkpoint
- **WHEN** the restarter runs without a state time-to-live and the validation job failed over without restoring a checkpoint after the newest Connect pod was created
- **THEN** it restarts the Connect pods

#### Scenario: A JobManager restart without a checkpoint
- **WHEN** the restarter runs without a state time-to-live and the JobManager restarted and relaunched the validation job without a checkpoint after the newest Connect pod was created
- **THEN** it restarts the Connect pods

#### Scenario: A job just started
- **WHEN** the restarter runs without a state time-to-live and the validation job started less than 60 s ago, or does not run all its tasks
- **THEN** it deletes no pod and leaves the restart to a later run

#### Scenario: Flink does not answer
- **WHEN** the restarter runs without a state time-to-live, Flink does not answer and every connector runs
- **THEN** it says that Flink does not answer, deletes no pod and exits with status 0

### Requirement: Restart of a connector that does not run
Without a state time-to-live, the restarter SHALL restart the Kafka Connect pods when a KafkaConnector of the validation, or one of its tasks, is `FAILED` or `UNASSIGNED` and the newest Connect pod is older than five minutes, also when Flink does not answer. When it cannot read the Connect pods, or there is none, it SHALL restart nothing.

#### Scenario: A failed connector
- **WHEN** the restarter runs without a state time-to-live, a connector of the validation or its task is `FAILED` or `UNASSIGNED`, and the newest Connect pod is older than five minutes
- **THEN** it restarts the Connect pods, also when Flink does not answer

#### Scenario: A failed connector of a pod just started
- **WHEN** a connector reports `FAILED` and the newest Connect pod is younger than five minutes
- **THEN** the restarter deletes no pod for it

#### Scenario: No Connect pod
- **WHEN** the restarter runs without a state time-to-live and there is no Connect pod, or the pods can't be listed
- **THEN** it deletes no pod

### Requirement: Sub-plans of equal digest are shared
The validation statementset SHALL let the planner share sub-plans of equal digest across its statements. The views SHALL output no event-time attribute, so that sharing cannot merge a sub-plan in which a column is an event-time attribute with one in which it is a plain timestamp.

#### Scenario: The setting
- **WHEN** the validation statementset is generated
- **THEN** it enables the reuse of optimize blocks by digest

#### Scenario: A package whose statements share view joins
- **WHEN** the validation of the e2e package is generated and deployed with sub-plan reuse on
- **THEN** every view outputs its write time as a plain timestamp, and the job runs without a planner error

### Requirement: Verdicts right after a job start
The validation SHALL give a verdict for a change within 60 s, also right after the job started, without waiting for a checkpoint. The two change data capture sources of the constraint tables SHALL keep the mini-batch interval of the other sources, so that their joins forward a watermark, and SHALL run Debezium under distinct server names, so that the second does not wait for the first one's metrics name before its snapshot.

#### Scenario: The settings
- **WHEN** the validation statementset and its tables are generated
- **THEN** the statementset treats change data capture events as possibly duplicated, and the constraint table and the constraint combination table name different Debezium server names

#### Scenario: Right after a job start
- **WHEN** a violating change is published right after the validation job started
- **THEN** its alert reaches `iff.alerts.bulk` within 60 s, as it does later

### Requirement: No idle sources
No source of the validation job SHALL be marked idle, so that no source's watermark is withheld from the operators downstream while its topic is quiet.

#### Scenario: The setting
- **WHEN** the validation statementset is generated
- **THEN** it sets the source idle timeout to 0 ms

#### Scenario: A node check over a quiet topic
- **WHEN** a part reaches a level that satisfies the node shape on its owner, and nothing else is written afterwards
- **THEN** the owner's node constraint alert closes within 60 s, without a checkpoint

### Requirement: The last record of a verdict counts
The validation MAY withdraw a verdict and set it again without a lasting change of the data: in the trigger topic as a verdict that changes and changes back, in `iff.alerts.bulk` as an alert that is cleared and raised again, or raised and cleared. The last record of a verdict and of an alert SHALL state what holds for the data, with the severity and the text that belong to it. A consumer SHALL NOT take one record of a pair for a lasting change.

#### Scenario: Identical values sent again
- **GIVEN** entities with satisfied and violated constraints, whose verdicts have settled
- **WHEN** their attribute values are sent again unchanged many times
- **THEN** once the job has read them and is quiet, the last record of every verdict and alert is the same as before, and every alert in Alerta has the state, severity and text it had before

#### Scenario: A value that keeps the alert
- **GIVEN** an alert that lists every solution
- **WHEN** a value behind a solution changes and the solution remains
- **THEN** the alert's last record is a raise with the same text

### Requirement: The text of an alert with several members has a fixed order
Where the text of a verdict lists the texts of several violated members, as for `sh:xone`, `sh:or` and `sh:and`, it SHALL list each distinct text once, sorted as texts, in Flink and in SQLite. The same violated members SHALL always give the same text, whatever the order in which their verdicts arrive.

#### Scenario: A member withdrawn and set again
- **GIVEN** an alert whose text lists two violated members
- **WHEN** the verdict of one of them is withdrawn and set again
- **THEN** the alert's last record has the same text as before

#### Scenario: Two entities with the same violations
- **WHEN** two entities violate the same two members, and their verdicts arrive in opposite orders
- **THEN** the texts of their alerts list the members in the same order
