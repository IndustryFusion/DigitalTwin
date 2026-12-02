# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: A resync without a state TTL replaces the job
When no replacement is asked for and the deployed validation statementset sets no state time-to-live, the resync SHALL run as a fresh replacement and say so before the first step, since a job without a state time-to-live passes no unchanged result on again.

#### Scenario: Without a replacement on a statementset without a state TTL
- **WHEN** the resync runs without a replacement while the validation runs with a statementset that sets no state time-to-live
- **THEN** its output says before the first step that the job is replaced by a fresh one because the statementset sets no state time-to-live, it reports every step of a fresh replacement in their order, the validation job runs with another job ID afterwards, and the command exits with status 0
