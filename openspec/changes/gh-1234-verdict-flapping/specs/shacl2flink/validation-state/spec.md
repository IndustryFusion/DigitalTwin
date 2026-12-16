# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Mini-batch with one-phase aggregation
The validation statementset SHALL process in mini-batches with an allowed latency of 500 ms and a size of 1000 records, and SHALL aggregate in one phase, without local pre-aggregation. An attribute update reaches the joins as the withdrawal of the old row and the addition of the new one; the two SHALL be folded before the joins and aggregates when they fall into one batch. A batch that ends between them, by its size or its time, writes a verdict that is corrected with the next batch ("The last record of a verdict counts").

#### Scenario: The settings
- **WHEN** the validation statementset is generated
- **THEN** it enables mini-batch with allow-latency 500 ms and size 1000, and sets the aggregation phase strategy to one phase

#### Scenario: The verdicts are those without mini-batch
- **WHEN** the end-to-end suites of the validation run against a job with mini-batch on
- **THEN** every alert they expect is raised and cleared as with mini-batch off, and the SQL tests give the same results as the SQLite oracle
