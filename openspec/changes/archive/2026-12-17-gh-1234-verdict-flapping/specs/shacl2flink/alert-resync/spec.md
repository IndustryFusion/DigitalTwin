# Spec Delta

## MODIFIED Requirements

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

### Requirement: Processed
The resync SHALL take the re-snapshot as processed only when every connector completed a snapshot that started after the resync began; after that, for a quiet period, the debezium-bridge, the validation job and Core Services have each read every topic they consume to its end; and then a marker the resync writes to Core Services' output topic, behind its records, has reached Alerta. The quiet period SHALL be longer than the maximum wait of Core Services, so that no alert still waits in it when the marker is written; a shorter one SHALL be refused before the first step. Only then SHALL it end the degraded state.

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

#### Scenario: A quiet period that is too short
- **WHEN** the resync is started with a quiet period of 5 s and Core Services waits at most 10 s
- **THEN** it stops before its first step and names both
