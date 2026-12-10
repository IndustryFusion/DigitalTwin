## ADDED Requirements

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
