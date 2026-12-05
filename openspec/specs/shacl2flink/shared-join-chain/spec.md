# shacl2flink/shared-join-chain Specification

## Purpose
Defines how the property and the relationship checks of the validation job read their join chain: once for all constraint kinds by default, with the same alerts as one branch per kind, a switch back, and the SQLite checks as the oracle of both forms.

## Requirements

### Requirement: One read of the join chain for all constraint kinds
By default, the property statement, the relationship statement and their node-focus variants SHALL read their join chain once and evaluate every constraint kind on that read. The fan-out SHALL be stateless and SHALL NOT pass through a single-parallelism exchange.

#### Scenario: The generated statements
- **WHEN** a package with property and relationship constraints of several kinds is built with the defaults
- **THEN** each of the four statements reads its join chain once and has no `UNION ALL` of constraint kinds

#### Scenario: The fan-out is built from the row
- **WHEN** the Flink statements are generated
- **THEN** each row is fanned out by an array built from its own columns, not by an array of constants

#### Scenario: The plan of the e2e package
- **WHEN** the e2e KMS is deployed with the defaults
- **THEN** the running job reads each statement's join chain once

### Requirement: The same alerts as one branch per kind
The shared form SHALL report the same alerts as one branch per kind: the same keys, events, severities and texts, for every constraint kind of the property and the relationship checks, and after the same changes.

#### Scenario: Every kind
- **WHEN** entities violate and meet constraints of every kind (count, class, node kind, datatype, `sh:in`, `sh:pattern`, the bounds, the lengths, `sh:hasValue`), on attributes at depth 1 and 2, with two datasetIds
- **THEN** both forms report the same alerts

#### Scenario: Retractions
- **WHEN** an attribute is deleted, an entity is deleted, and a deleted entity is created again with its attributes
- **THEN** both forms withdraw and raise the same alerts, and their final alerts are the same

#### Scenario: No state TTL
- **WHEN** the Flink statements are generated
- **THEN** they carry no state TTL hint

### Requirement: The switch back to one branch per kind
`create_sql_checks_from_shacl.py --no-shared-joins`, `SHACL2FLINK_SHARED_JOINS=0` and `make build SHARED_JOINS=0` SHALL generate one branch per constraint kind. `--shared-joins` and `SHACL2FLINK_SHARED_JOINS=1` SHALL generate the shared form. A flag SHALL win over the environment.

#### Scenario: The flag
- **WHEN** the checks are generated with `--no-shared-joins`
- **THEN** every constraint kind is a branch of its own over the join chain

#### Scenario: The environment
- **WHEN** `SHACL2FLINK_SHARED_JOINS=0` is set and no flag is given
- **THEN** one branch per kind is generated; with `SHACL2FLINK_SHARED_JOINS=1` or unset, the shared form

#### Scenario: Switching needs a fresh start
- **WHEN** an operator reads the shacl2flink README on the switch
- **THEN** it says that switching either way changes the job's topology and needs a fresh start of the validation job, with its re-snapshot

### Requirement: The SQLite checks are the oracle of both forms
The SQLite checks SHALL evaluate the same form as the Flink statements, so that the SQL tests check the default form.

#### Scenario: The SQL tests
- **WHEN** the SQL tests (`kms-constraints`, `sql-cases`, `kms-rules`, `kms-udf`) run with the defaults
- **THEN** they pass with their expectations unchanged
