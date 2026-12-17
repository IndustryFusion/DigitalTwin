## ADDED Requirements

### Requirement: A job in a restart loop
The watchdog SHALL raise `RestartLoop` on the validation's statementset or on Core Services, critical and without timeout, when that job failed over at least as often as configured within the configured window (3 times within 10 minutes by default), and SHALL keep it critical until it closes. The alert SHALL name the job, its state, the number of failovers in the window and the newest root cause in one line.

#### Scenario: A job that fails again and again
- **WHEN** a job is `RUNNING` and failed over 3 times within the last 10 minutes
- **THEN** `RestartLoop` is critical and names the job, the 3 failovers and the cause of the newest one

#### Scenario: A single failover
- **WHEN** a job failed over once or twice within the window, and wasn't in a restart loop before
- **THEN** no `RestartLoop` is raised

#### Scenario: Flink waits between two restarts
- **WHEN** a job was in a restart loop, and only 2 failovers are still within the window
- **THEN** `RestartLoop` stays critical

#### Scenario: The job ended after the loop
- **WHEN** a job that was in a restart loop is `FAILED`, or has been `RESTARTING` for longer than the window, without a new failover
- **THEN** `RestartLoop` stays critical and names that state

### Requirement: End of a restart loop
The watchdog SHALL close `RestartLoop` of a job when the job has been `RUNNING` for a whole window without a failover, or when it was stopped or removed on purpose: its statementset or its `FlinkSessionJob` doesn't exist, or the job is `CANCELED` or `FINISHED`. In every other case, and when the job can't be read, it SHALL leave the alert as it is.

#### Scenario: The job runs again
- **WHEN** a job has been `RUNNING` for the whole window and didn't fail over in it
- **THEN** `RestartLoop` is normal and closes

#### Scenario: A new job in its place
- **WHEN** a job in a restart loop was replaced by a new one, which has been `RUNNING` for less than the window
- **THEN** `RestartLoop` stays as it is until the new job has run for the window

#### Scenario: Removed during a loop
- **WHEN** the statementset of a job in a restart loop was deleted
- **THEN** `RestartLoop` is normal and says that the job was removed; `StatementsetState` reports the missing statementset as before

#### Scenario: Stopped during a loop
- **WHEN** a job in a restart loop was cancelled
- **THEN** `RestartLoop` is normal and says that the job was stopped

#### Scenario: Flink not readable
- **WHEN** the watchdog can't read the job or its exceptions from Flink, or can't tell whether the statementset exists
- **THEN** it posts no `RestartLoop` for that job, so the alert stays as it was

### Requirement: No refresh during a restart loop
While the validation job is in a restart loop, `ValidationConsistency` SHALL be a warning that the consistency can't be assessed because the job keeps restarting, without asking for a refresh; a kept inconsistency or a marked resync SHALL take precedence. The Kafka Connect restarter SHALL NOT restart Kafka Connect because of that job.

#### Scenario: The consistency during a loop
- **WHEN** the validation job is in a restart loop, and no inconsistency is kept and no resync is marked
- **THEN** `ValidationConsistency` is a warning that names the restart loop and asks for no refresh

#### Scenario: The restarter during a loop
- **WHEN** the statementset sets no state TTL, and the job's state was emptied by a failover that is part of a restart loop
- **THEN** the restarter restarts nothing and says why

#### Scenario: After the loop
- **WHEN** the restart loop is over and no complete refresh followed the last failover
- **THEN** `ValidationConsistency` reports the state as rebuilding, and the restarter may act again

### Requirement: The MQTT bridge without a Kafka producer
The watchdog SHALL report `BridgeHealth` of the MQTT bridge as critical while the bridge has no connection to Kafka, also when its pod is ready: when the last of the bridge's log lines on its Kafka producer within 3 minutes says that it could not connect. The alert SHALL say that values from devices don't reach Kafka, and that the bridge keeps trying.

#### Scenario: Ready without a producer
- **WHEN** the bridge's pod is ready and its log says for the last time that it could not connect its Kafka producer
- **THEN** `BridgeHealth` of the MQTT bridge is critical

#### Scenario: Connected after failed attempts
- **WHEN** the bridge's log says, after failed attempts, that the producer is connected
- **THEN** `BridgeHealth` follows the pods' readiness as before

#### Scenario: The log can't be read
- **WHEN** the watchdog can't read the bridge's log
- **THEN** `BridgeHealth` follows the pods' readiness as before
