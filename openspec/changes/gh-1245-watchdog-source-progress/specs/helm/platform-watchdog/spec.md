## ADDED Requirements

### Requirement: Source progress
The watchdog SHALL raise a critical alert, without timeout, as the event `SourceProgress` on the job's resource, for each stalled Kafka source partition of the validation job or of Core Services: one that holds records after the job's position, while that position has not moved across the watchdog's runs for longer than the stall span (configured, 10 minutes by default). It SHALL close the alert when no partition of that job is stalled any more.

#### Scenario: A source that reads nothing after a restore
- **WHEN** a source of the validation job reports `currentOffset` -1 for a partition, and records that came after the watchdog first saw this stay unread for longer than the stall span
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

### Requirement: The position of a source that has read nothing
Flink reports `currentOffset` -1 for a source that has read no record since its job started, also when it starts at the end of its topic or was restored from a checkpoint. The watchdog SHALL then take the end that the partition had when it first saw this for the job as the job's position.

#### Scenario: A new job on a topic with older records
- **WHEN** a job that reads a topic from its end was just deployed, and no record came since
- **THEN** no stall is reported, however many older records the partition holds and however long this lasts

#### Scenario: A restored job with nothing new to read
- **WHEN** a job was restored from a checkpoint after it had read everything, and no record came since
- **THEN** no stall is reported

#### Scenario: The first record
- **WHEN** the source reads a record after that
- **THEN** its position is the one Flink reports

### Requirement: Sources not assessable
When the watchdog can't read a job's source positions from Flink, or the partitions' offsets from Kafka, it SHALL neither raise nor close a stall alert for that job, and SHALL raise `SourcesUnknown` on the job's resource, a warning that its sources can't be assessed, naming what it could not read. `SourcesUnknown` SHALL close when they can be assessed again.

#### Scenario: Offsets not readable
- **WHEN** the watchdog can't read the partitions' offsets
- **THEN** no stall alert is raised or closed, and a warning names the offsets as unreadable

#### Scenario: Positions not readable
- **WHEN** Flink doesn't answer a job's source metrics
- **THEN** no stall alert is raised or closed for that job, and a warning names the metrics as unreadable
