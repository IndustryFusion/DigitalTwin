# shacl2flink/alert-resync Specification

## Purpose
Defines how one command brings the SHACL alerts in Alerta in line with what the validation finds now, whether the validation job was started fresh, restored or kept running before, when the resync counts as processed, and how the platform shows the validation as degraded while it runs.

## Requirements

### Requirement: One command for the resync
The resync SHALL run from one command in shacl2flink, on the deployed validation, in these steps, each after the previous completed: mark the validation degraded, stop the job if a replacement is asked for, close the SHACL alerts, reset Core Services, install the new package if the replacement is by a new package, start the stopped job or the new package's job, trigger a complete re-snapshot, wait until it is processed, end the degraded state. It SHALL report each step's start and end.

#### Scenario: Without replacing the job
- **WHEN** the resync runs without a replacement while the validation runs with a statementset that sets a state time-to-live
- **THEN** its output reports the steps without stopping and starting the job, in this order, each starting after the previous one ended, the validation job has the same job ID afterwards, and the command exits with status 0

#### Scenario: With a fresh job
- **WHEN** the resync runs with a fresh replacement
- **THEN** its output reports every step except the install, in this order, the validation job runs with another job ID afterwards, and the command exits with status 0

#### Scenario: No validation deployed
- **WHEN** the resync runs without a replacement by a new package while no validation statementset is deployed
- **THEN** it exits with a non-zero status before the first step, its message says to deploy the validation first, and no alert has been changed

### Requirement: A resync without a state TTL replaces the job
When no replacement is asked for and the deployed validation statementset sets no state time-to-live, the resync SHALL run as a fresh replacement and say so before the first step, since a job without a state time-to-live passes no unchanged result on again.

#### Scenario: Without a replacement on a statementset without a state TTL
- **WHEN** the resync runs without a replacement while the validation runs with a statementset that sets no state time-to-live
- **THEN** its output says before the first step that the job is replaced by a fresh one because the statementset sets no state time-to-live, it reports every step of a fresh replacement in their order, the validation job runs with another job ID afterwards, and the command exits with status 0

### Requirement: A resync refuses to start
The resync SHALL refuse to start while another resync runs or `iff.alerts` has more than one partition.

#### Scenario: Another resync running
- **WHEN** the resync runs while another resync is marked as running and its time limit has not passed
- **THEN** it exits with a non-zero status before the first step, its message names the running resync and its step, and no alert, job or mark has been changed

#### Scenario: More than one partition of iff.alerts
- **WHEN** the resync runs while `iff.alerts` has more than one partition
- **THEN** it exits with a non-zero status before the first step, its message names the number of partitions, and no alert, job or mark has been changed

### Requirement: A fresh job replays nothing
With a fresh replacement or a replacement by a new package, the resync SHALL stop the validation job and, before a new job starts, remove every record from the topics the job writes and reads back: those of `constraint_table`, `constraint_combination_table` and `constraint_trigger_table`. It SHALL delete no topic and remove no record from any other topic. With a fresh replacement the new job SHALL run the deployed statementset unchanged, with a new package the package's statementset.

#### Scenario: A raise of the previous job
- **GIVEN** a raise in `constraint_trigger_table`, written before the resync, for a constraint that is satisfied now
- **WHEN** a resync with a fresh job or with a new package has completed
- **THEN** none of the three topics holds a record written before the job was stopped, and no alert is open for that resource and constraint

#### Scenario: Topics kept
- **WHEN** a resync with a fresh job or with a new package runs
- **THEN** every KafkaTopic resource exists throughout with the same topic ID in Kafka, and a record written to `iff.ngsild.entities` before the resync can still be read afterwards

### Requirement: Restore from a checkpoint
The resync SHALL accept, as the other kind of replacement, a restore of the validation job from a checkpoint or savepoint given by its path, which keeps the job's topics as they are. As long as the platform can't start the statementset from a given checkpoint, the resync SHALL refuse this option before its first step and name what is missing.

#### Scenario: Not supported yet
- **WHEN** the resync is run with a restore from a checkpoint on a platform that can't start the statementset from one
- **THEN** it exits with a non-zero status before the first step, its message says that the statementset can't be started from a given checkpoint yet, and no alert, job or topic has been changed

#### Scenario: Restored
- **GIVEN** a platform that can start the statementset from a given checkpoint
- **WHEN** the resync runs with a restore from a retained checkpoint
- **THEN** the new job reports that checkpoint as restored, the job's topics were not emptied, and the other steps run as with a fresh job

### Requirement: Only SHACL alerts are closed
The close step SHALL close every alert of service `SHACL Validator` that is not closed, whatever its status, and SHALL change no other alert. When the job was stopped, the step SHALL begin only after Alerta has received no SHACL alert for a settle time. It SHALL complete only when no SHACL alert is left that is not closed.

#### Scenario: Every status
- **GIVEN** SHACL alerts that are open, acknowledged, shelved and expired
- **WHEN** the close step has completed
- **THEN** all of them are closed

#### Scenario: Other alerts
- **GIVEN** an open alert of another service, such as the platform watchdog's alerts of service `System`
- **WHEN** the resync has completed
- **THEN** that alert has the same status and severity as before, and its history has no entry from the close step

#### Scenario: Many alerts
- **GIVEN** more SHACL alerts that are not closed than Alerta changes in one request
- **WHEN** the close step has completed
- **THEN** none of them is left that is not closed

#### Scenario: A raise of the stopped job in flight
- **GIVEN** a raise of the stopped job that reaches Alerta shortly after the job was stopped
- **WHEN** the close step has completed
- **THEN** that alert is closed

### Requirement: Core Services forwards unchanged raises again
The reset step SHALL empty `iff.alerts.bulk` and then replace the running Core Services job with one that restores no state. It SHALL complete only when exactly one Core Services job runs with all its tasks and its reader of `iff.alerts.bulk` holds its partition, before the re-snapshot. After it, Core Services SHALL forward the first settled state it receives for each resource and event, even when its severity and text equal those it forwarded before (`contracts/alert-forwarding`).

#### Scenario: A new job
- **WHEN** the reset step has completed
- **THEN** Flink runs exactly one job named `Core Services`, with another job ID than before, all its tasks running and no checkpoint restored

#### Scenario: A reader placed late
- **GIVEN** a new Core Services job that runs with all its tasks, whose reader of `iff.alerts.bulk` has no partition yet
- **WHEN** the reset step waits
- **THEN** it completes only once the reader holds its partition, and no re-snapshot is triggered before

#### Scenario: An unchanged raise is forwarded
- **GIVEN** a raise that Core Services forwarded before the resync
- **WHEN** the same raise, with the same severity and text, arrives after the reset step
- **THEN** Core Services forwards it to Alerta

#### Scenario: A raise from before the resync
- **GIVEN** a resync with a replacement of the validation job, and an alert that was raised seconds before the job was stopped and that the resync has closed
- **WHEN** the new Core Services job starts and reads its look-back time
- **THEN** that raise is not forwarded

### Requirement: A complete re-snapshot
After the reset step, and after the job started if it was stopped, the resync SHALL start a complete snapshot of every Debezium connector feeding the validation. A snapshot SHALL count only when it started after the resync began and completed. The periodic restart of the Connect pods SHALL stay enabled during the resync. With a fresh job, it SHALL trigger the re-snapshot only once the new job reads the topics the snapshot writes.

#### Scenario: Snapshot after the start
- **WHEN** the re-snapshot step has completed
- **THEN** the log of each connector shows a snapshot that started after the resync began and completed

#### Scenario: A snapshot that dies halfway
- **GIVEN** a connector whose snapshot started after the resync began and did not complete
- **WHEN** the resync waits for the snapshot
- **THEN** that snapshot does not count, and the resync goes on waiting for a completed one until its time limit

#### Scenario: The periodic restart
- **WHEN** a resync runs
- **THEN** the periodic restart of the Connect pods is not suspended at any time, and a snapshot it started after the resync began counts like the resync's own

### Requirement: Processed
The resync SHALL take the re-snapshot as processed only when every connector completed a snapshot that started after the resync began; after that, for a quiet period, the debezium-bridge, the validation job and Core Services have each read every topic they consume to its end; and then a marker the resync writes to Core Services' output topic, behind its records, has reached Alerta. Only then SHALL it end the degraded state.

#### Scenario: Records left
- **GIVEN** every connector completed a snapshot after the resync began
- **WHEN** the validation job or Core Services has not yet read one of its source topics to the end
- **THEN** the resync keeps waiting and `ValidationConsistency` stays a warning

#### Scenario: A backlog in front of Alerta
- **GIVEN** the three consumers were quiet for the quiet period, and records of Core Services' output that the alerta-bridge has not yet posted to Alerta
- **WHEN** the resync waits for its marker
- **THEN** it keeps waiting and `ValidationConsistency` stays a warning until the marker is in Alerta, and by then every alert written before the marker is in Alerta too

#### Scenario: Quiet
- **WHEN** every connector completed a snapshot after the resync began, the three consumers have read their topics to the end throughout the quiet period, and the marker written after it has reached Alerta
- **THEN** the wait step completes, and the marker is a closed alert of service `System`, not a SHACL alert

### Requirement: The quiet period outlasts the wait of an alert
The quiet period after the re-snapshot SHALL be longer than the maximum wait of Core Services, so that no alert still waits in it when the marker is written. A shorter one SHALL be refused before the first step.

#### Scenario: A quiet period that is too short
- **WHEN** the resync is started with a quiet period of 5 s and Core Services waits at most 10 s
- **THEN** it stops before its first step and names both

### Requirement: Degraded while the resync runs
From its first step until the re-snapshot is processed, the resync SHALL keep the platform watchdog's `ValidationConsistency` alert a warning that the SHACL validation is degraded, a resync is in progress and the SHACL alerts are incomplete, naming the current step. The alert SHALL become normal only after the re-snapshot is processed, unless the watchdog keeps an inconsistency.

#### Scenario: During the resync
- **WHEN** a step of the resync runs
- **THEN** `ValidationConsistency` is a warning that names the resync and that step

#### Scenario: Snapshot completed, not yet processed
- **WHEN** every connector completed its snapshot but the validation job has not read its source topics to the end
- **THEN** `ValidationConsistency` is still a warning

#### Scenario: After the resync
- **WHEN** the resync has completed and the watchdog keeps no inconsistency
- **THEN** `ValidationConsistency` is normal

### Requirement: A failed resync stops
When a step fails or does not complete within its time limit, the resync SHALL stop without starting a later step, exit with a non-zero status, name the step, and leave `ValidationConsistency` critical, naming that step, until a later resync completes.

#### Scenario: Alerta unreachable
- **WHEN** Alerta can't be reached during the close step
- **THEN** the resync exits with a non-zero status, its message names the close step, Core Services runs the same job as before, and `ValidationConsistency` is critical, naming the close step

#### Scenario: Not processed in time
- **WHEN** a consumer still has records left to read, or the marker has not reached Alerta, when the wait step's time limit has passed
- **THEN** the resync exits with a non-zero status, names the wait step and the consumer or the marker, and `ValidationConsistency` is critical, naming the wait step

### Requirement: A stopped validation names the command that completes it
If the job was stopped and not started again, the message SHALL say that the validation doesn't run and name the command: for a replacement by a new package the deploy of that package, for the others the resync. Running that command again SHALL complete it.

#### Scenario: Failed while the job is stopped
- **WHEN** a resync with a fresh job fails after the job was stopped and before it was started
- **THEN** its message says that the SHACL validation doesn't run and names the command to run again

#### Scenario: Failed while the job of a new package is stopped
- **WHEN** a resync with a new package fails after the job was stopped and before the new package's job was started
- **THEN** its message says that the SHACL validation doesn't run and names the deploy of the package as the command to run again, not a resync with a fresh job

#### Scenario: Run again
- **WHEN** the resync is run again after a failed step, with the cause removed
- **THEN** it completes every step, exits with status 0, and `ValidationConsistency` is normal afterwards unless the watchdog keeps an inconsistency

### Requirement: Alerts after the resync
After a resync, with or without a replacement of the job, the SHACL alerts that are not closed SHALL be exactly those of the constraints that the current entities violate. This SHALL hold for count constraints and for every other constraint type.

#### Scenario: A count constraint satisfied now
- **GIVEN** an open alert of a count constraint that the entity satisfies now
- **WHEN** the resync has completed
- **THEN** the alert is closed

#### Scenario: Another constraint type satisfied now
- **GIVEN** an open alert of a value constraint that the entity satisfies now
- **WHEN** the resync has completed
- **THEN** the alert is closed

#### Scenario: Still violated
- **GIVEN** an open alert of a constraint that the entity still violates
- **WHEN** the resync has completed
- **THEN** within one minute the alert is open, with the same severity and text, and its history shows it was closed by the resync and opened again

#### Scenario: An entity that no longer exists
- **GIVEN** an open alert for an entity that no longer exists
- **WHEN** the resync has completed
- **THEN** the alert is closed, and it is still closed two minutes later

### Requirement: Replace the validation by a new package
The resync SHALL accept, as a third kind of replacement, the replacement of the validation by a new package. It SHALL run as with a fresh job, with the install step between resetting Core Services and starting the job: install the new package, which writes its constraint and knowledge tables and creates its statementset, also when the package's chart equals the one installed before. Its time limit SHALL include the install step.

#### Scenario: A new package over a running validation
- **WHEN** a resync with a new package runs while a validation job runs
- **THEN** its output reports the steps in this order: mark, stop, close, reset, install, start, re-snapshot, processed, end. The tables were written only after the old job was stopped, the validation runs with another job ID and the new package's statements, and the command exits with status 0

#### Scenario: A package whose chart is unchanged
- **WHEN** a resync with a new package runs whose statementset and chart equal the deployed ones and whose knowledge table differs
- **THEN** the install step creates the statementset again after the stop deleted it, and the new job runs

#### Scenario: The install fails
- **WHEN** the install step of a resync with a new package fails
- **THEN** the resync exits with a non-zero status naming the install step, and the watchdog reports the resync as failed in that step until a later resync completes

### Requirement: The new package's job is started, not the stopped one
With a new package, the start step SHALL wait for the statementset the install created and for its job, and SHALL NOT create the stopped statementset again; a stopped statementset kept by an earlier failed resync SHALL be discarded and SHALL NOT refuse the run. With no statementset deployed, the resync SHALL skip the stop step and run the others.

#### Scenario: The started statementset
- **WHEN** a resync with a new package has completed over a running validation
- **THEN** the deployed statementset is the new package's, and no stopped statementset is kept for a later start

#### Scenario: After a failed resync with a fresh job
- **WHEN** a resync with a fresh job failed after its stop, and a resync with a new package runs next
- **THEN** it runs, installs and starts the new package, and the kept statementset of the failed resync is gone afterwards

#### Scenario: A new package with no validation deployed
- **WHEN** a resync with a new package runs while no validation statementset is deployed
- **THEN** it skips the stop step, installs the package and starts its job, and exits with status 0

### Requirement: The resync's Kafka clients run outside the broker
When the Kafka command-line clients are available and the bootstrap service can be reached, the resync SHALL run every Kafka client it uses, those that write tombstones, the marker and the deletion of records included, in its own process against the bootstrap service, and not inside a broker's container. Only when that is not possible SHALL it run them inside the broker, and it SHALL say which way it uses before its first step.

#### Scenario: A large knowledge switch
- **GIVEN** a broker with a memory limit of 800Mi
- **WHEN** the deployer replaces a validation by a package whose knowledge removes more than 200000 keys of the running package's knowledge
- **THEN** the resync completes, the broker's container was not restarted, and the knowledge the validation reads is exactly the new package's

#### Scenario: Without clients
- **WHEN** the resync runs on a machine without the Kafka clients
- **THEN** its output says before the first step that it runs the clients inside the broker, and it completes as before

### Requirement: A new package's tables are written while Core Services restarts
When the resync replaces the validation by a new package and gets the install in two parts, it SHALL write the new package's tables while Core Services restarts, and create the new statementset only after the new Core Services job runs and reads its alerts topic. A failure of the tables SHALL end the reset step before any statementset is created.

#### Scenario: A new package
- **WHEN** a new package replaces the validation
- **THEN** its tables are written after the old job is gone and while Core Services restarts, and its statementset exists only after Core Services runs again

#### Scenario: The tables fail
- **WHEN** the tables of the new package cannot be written
- **THEN** the resync fails in the reset step, and no statementset is created

### Requirement: The knowledge a package removes is dropped while the validation catches up
When the resync replaces the validation by a new package, it SHALL write the tombstones of the knowledge the package removes after the new job runs, before it triggers the re-snapshot, while the validation is still marked degraded; the running job drops those keys.

#### Scenario: A package removes knowledge
- **WHEN** a new package lacks a key that is live in iff.rdf
- **THEN** that key gets a tombstone after the new job runs with all its tasks and before the Connect pods are deleted, and the degraded mark is removed only after it

### Requirement: A new package's job reads no earlier knowledge
When the resync replaces a deployed validation by a new package, its stop step SHALL also empty `iff.rdf` after the old job stopped and before the new package's tables are written, so the new job reads only the knowledge written after it; keys re-sent in between SHALL still get their tombstones. A first package, a fresh job and a resync without replacement SHALL leave `iff.rdf` alone.

#### Scenario: A replace
- **WHEN** a new package replaces a running validation
- **THEN** `iff.rdf` is emptied in the stop step, after the old job stopped, and the new job reads only the records written after it

#### Scenario: A key re-sent after the emptying
- **WHEN** a Connect restart re-sends a key of the old knowledge after the emptying
- **THEN** that key gets a tombstone before the re-snapshot

#### Scenario: No replace by a package
- **WHEN** the resync runs with a fresh job, without replacement, or deploys a first package
- **THEN** no record of `iff.rdf` is deleted
