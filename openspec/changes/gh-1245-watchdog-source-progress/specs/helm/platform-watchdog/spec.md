## ADDED Requirements

### Requirement: Source progress
The watchdog SHALL raise a critical alert, without timeout, for each Kafka source partition of the validation job or of Core Services that is stalled. A partition is stalled when it holds records after the position the job has read, and that position has not moved across the watchdog's runs for longer than the stall span, a configured duration of 10 minutes by default. The watchdog SHALL close the alert when no partition of that job is stalled any more.

#### Scenario: A source that reads nothing after a restore
- **WHEN** a source of the validation job reports `currentOffset` -1 for a partition that holds records, for longer than the stall span
- **THEN** the alert is critical, without timeout, and names the validation job, the topic, the partition, that nothing has been read, and the records left

#### Scenario: A source that stops moving
- **WHEN** a source's position stays the same for longer than the stall span while its partition holds records after it
- **THEN** the alert is critical and names the position and the records left

#### Scenario: A source that is behind but moving
- **WHEN** a source has records left but its position moved since the previous run
- **THEN** no stall is reported

#### Scenario: A partition without records to read
- **WHEN** a partition holds no record after the job's position, also with `currentOffset` -1 on an empty partition
- **THEN** no stall is reported

#### Scenario: Shorter than the stall span
- **WHEN** a position has not moved for less than the stall span
- **THEN** no stall is reported yet

#### Scenario: The source reads again
- **WHEN** a stalled partition's position moves, or it holds no record after the position any more, and no other partition of that job is stalled
- **THEN** the alert is closed

#### Scenario: Core Services
- **WHEN** a source of Core Services is stalled
- **THEN** the alert names Core Services, as it does for the validation job

### Requirement: Sources not assessable
When the watchdog can't read a job's source positions from Flink, or the partitions' offsets from Kafka, it SHALL neither raise nor close a stall alert for that job, and SHALL warn that the job's sources can't be assessed, naming what it could not read.

#### Scenario: Offsets not readable
- **WHEN** the watchdog can't read the partitions' offsets
- **THEN** no stall alert is raised or closed, and a warning names the offsets as unreadable

#### Scenario: Positions not readable
- **WHEN** Flink doesn't answer a job's source metrics
- **THEN** no stall alert is raised or closed for that job, and a warning names the metrics as unreadable
