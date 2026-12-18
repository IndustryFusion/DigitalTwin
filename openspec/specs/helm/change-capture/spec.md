# helm/change-capture Specification

## Purpose
Defines how the two Debezium connectors capture the changes of Scorpio's database and of the knowledge's database: that a restart of Kafka Connect passes on what was changed while it was down, deletions included, before its snapshot; that a heartbeat lets that catch-up end also in a quiet database; and that the heartbeat's table is set up by the platform and its failure is visible.

## Requirements

### Requirement: Changes made while Connect is down
After a restart of Kafka Connect or of a Debezium task, the connectors SHALL pass on every change that the database made since the last position they stored, in the order the database made them, deletions included, before anything else.

#### Scenario: An entity deleted while Connect is down
- **WHEN** an entity is deleted in Scorpio while Kafka Connect is down, and Connect starts again
- **THEN** the deletion reaches `iff.ngsild.attributes` and `iff.ngsild.entities`, the history marks the entity's attributes as deleted, and its alerts close

#### Scenario: Values written while Connect is down
- **WHEN** an attribute gets several values while a Debezium task is failed, and the task is restarted
- **THEN** each of the values reaches the history, in their order

### Requirement: A complete snapshot at every start
Every start of a Debezium task SHALL still publish the whole table of its connector, after the changes of the downtime, so that the last record of each row is its current state.

#### Scenario: A restart for a refresh
- **WHEN** Kafka Connect is restarted to refresh the validation
- **THEN** both tables are published completely, and the watchdog counts it as a refresh as before

### Requirement: Upgrade without a step
A platform that ran the connectors with `snapshot.mode: always` SHALL keep its stored positions on the upgrade; the first start SHALL pass on the changes since then, and then the snapshot.

#### Scenario: The first start after the upgrade
- **WHEN** the connectors start with the new image for the first time
- **THEN** they stream from the position the old ones stored, and then publish both tables

### Requirement: A snapshot also in a quiet database
After a restart, the catch-up SHALL end and the snapshot SHALL come within a minute also when nothing is written to the database. Each connector SHALL update one row of a table `debezium_heartbeat` in its database every 5 seconds for that, and that table SHALL be in no topic of the platform.

#### Scenario: A restart for a refresh while the knowledge doesn't change
- **WHEN** Kafka Connect is restarted and nothing changes in the knowledge's database afterwards
- **THEN** the rdf connector still publishes its table completely within a minute

#### Scenario: No heartbeat in the platform's topics
- **WHEN** the heartbeat updates its row
- **THEN** no record of it reaches `iff.ngsild.public.entity`, `iff.rdf`, the bridges, the validation or the history; its records go to `__debezium-heartbeat.<prefix>`, kept for one hour

### Requirement: The heartbeat table is set up and its failure is visible
The kafka release SHALL create the heartbeat table in Scorpio's and in the knowledge's database on every install and upgrade, without changing one that exists, and SHALL fail when it can't. While a connector can't update the table, its task SHALL keep running and passing on changes, and the platform watchdog SHALL raise `ConnectorState` as critical for that connector, naming the failed heartbeat.

#### Scenario: An upgrade of an existing platform
- **WHEN** the kafka release is upgraded on a platform whose databases have no heartbeat table, and then again
- **THEN** the first run creates both tables with their row and the right to update it, and the second run changes nothing

#### Scenario: The table is missing
- **WHEN** a connector's heartbeat table is missing or not writable
- **THEN** the connector logs `Could not execute heartbeat action` every 5 seconds and goes on passing on changes, its snapshot after a restart in a quiet database waits, and the watchdog's `ConnectorState` alert for it is critical and names the heartbeat and the Job that creates the table
