# helm/platform-watchdog Specification

## Purpose
Defines what the platform watchdog decides about the consistency of the streaming SHACL validation and the Debezium connectors that feed it, and how it reports that in Alerta, so that an operator knows whether the validation is consistent, needs a refresh, or needs a redeployment.

## Requirements

### Requirement: Complete refreshes
The watchdog SHALL determine, for each Debezium connector feeding the validation, the last refresh that completed, with the time it started and the time it completed, from the connector's log. A restart of the Connect pods SHALL NOT count as a refresh.

#### Scenario: A refresh that dies halfway
- **WHEN** a connector's snapshot starts and does not complete, for example because its task failed
- **THEN** it does not count as a refresh, and the last complete refresh stays the one before

#### Scenario: Young pods without a refresh
- **WHEN** the Connect pods were restarted on schedule but a connector completed no snapshot since
- **THEN** the watchdog does not report the refresh as on time

### Requirement: Emptied validation state
The watchdog SHALL determine when the state of the validation job was last emptied: when the job started, when it failed over, or when the Flink JobManager restarted, each unless a checkpoint was restored then. It SHALL read this from the Flink REST API and the JobManager pod.

#### Scenario: A failover without a checkpoint
- **WHEN** the validation job fails over and no checkpoint is restored
- **THEN** the time of the failover is when the state was last emptied

#### Scenario: A failover restored from a checkpoint
- **WHEN** the validation job fails over and restores a checkpoint
- **THEN** the state does not count as emptied

#### Scenario: A JobManager restart
- **WHEN** the JobManager restarts after the job started and no checkpoint is restored
- **THEN** the time of the restart is when the state was last emptied

### Requirement: Flink not readable
When the watchdog can't read the validation job, because Flink doesn't answer or the statementset reports no job, it SHALL NOT judge the consistency: it SHALL neither raise nor end an inconsistency, SHALL keep posting an inconsistency it kept, and otherwise SHALL warn that the consistency can't be assessed, naming the cause, unless it reports a resync.

#### Scenario: Flink down with a kept inconsistency
- **WHEN** the watchdog can't read the job while it keeps an inconsistency
- **THEN** `ValidationConsistency` stays critical

#### Scenario: Flink down otherwise
- **WHEN** the watchdog can't read the job, keeps no inconsistency and no resync is marked
- **THEN** `ValidationConsistency` is a warning that the consistency can't be assessed, naming whether Flink doesn't answer or the statementset reports no job, and no inconsistency is raised

#### Scenario: No job during a resync
- **WHEN** the statementset reports no job because a resync stopped it, and the watchdog keeps no inconsistency
- **THEN** `ValidationConsistency` reports the resync, and no inconsistency is raised

### Requirement: Observing anew after Flink was not readable
After a span without the job longer than the gap limit the watchdog SHALL observe anew. The gap limit is a quarter of the deployed state TTL; when the deployed statementset sets no state TTL, it is a quarter of the helm value `flink.ttl`.

#### Scenario: Flink answers again
- **WHEN** the watchdog can read the job again after it could not for more than the gap limit
- **THEN** it observes anew from that run, and takes no gap from the time it could not read the job

#### Scenario: Flink answers again without a state TTL
- **WHEN** the deployed statementset sets no state TTL and the watchdog can read the job again after it could not for more than a quarter of `flink.ttl`
- **THEN** it observes anew from that run

#### Scenario: One unreadable run
- **WHEN** the watchdog could not read the job or a Connect log for a shorter span
- **THEN** it judges on as after a skipped run, so a window missed across that span is still found

### Requirement: Inconsistent validation state
When the deployed statementset sets a state TTL and a key can have gone longer than that TTL without a complete refresh while the job had state, the watchdog SHALL raise a critical alert `ValidationConsistency` on the statementset that does not time out, measured from the start of the previous complete refresh, or from when the state was emptied if no refresh followed it. When the statementset can't be read, the TTL SHALL be the helm value `flink.ttl`, as before.

#### Scenario: A missed window
- **WHEN** a complete refresh ends more than the TTL after the start of the previous complete refresh
- **THEN** the alert is critical, without timeout, and names the connector and the times

#### Scenario: No refresh within the TTL
- **WHEN** more than the TTL has passed since the start of the last complete refresh, and none followed
- **THEN** the alert is critical already, before any refresh comes

### Requirement: An inconsistency stays until the state is emptied
The alert of an inconsistent validation state SHALL stay until the state has been emptied, also when closed by hand.

#### Scenario: The next refresh
- **WHEN** a complete refresh follows after the window was missed
- **THEN** the alert stays critical

#### Scenario: Closed by hand
- **WHEN** an operator closes the alert while the state has not been emptied
- **THEN** the next run raises it again

#### Scenario: Emptied after it
- **WHEN** the state is emptied after the window was missed, by a redeployment, a failover or a JobManager restart
- **THEN** the inconsistency ends, and the watchdog reports the state as rebuilding

### Requirement: No inconsistency without a state TTL
When the statementset is readable and sets no state TTL, nothing expires, and the watchdog SHALL raise no new inconsistency however long ago the last complete refresh was; it SHALL say in its output that the statementset has no state ttl.

#### Scenario: No state TTL
- **WHEN** the deployed statementset sets no state TTL and the last complete refresh of every connector started far longer ago than any TTL
- **THEN** `ValidationConsistency` is normal and reports the state as consistent, no critical `ValidationConsistency` is posted, and the output says that the statementset has no state ttl

### Requirement: Repair of an inconsistent state
The alert of an inconsistent state SHALL name the repair: the resync of the SHACL alerts with a fresh validation job, by its command, which stops the job, empties its topics, closes the open SHACL alerts, restarts Core Services without state, starts the job and waits until a complete refresh has been processed. It SHALL say whether a checkpoint taken before the state went stale could restore a consistent state instead.

#### Scenario: The repair
- **WHEN** the state is inconsistent
- **THEN** the alert names the resync command with a fresh job and its steps in their order

#### Scenario: No checkpoint
- **WHEN** the job has completed no checkpoint
- **THEN** the alert says that no checkpoint can restore the state

#### Scenario: A checkpoint before the state went stale
- **WHEN** the job completed a checkpoint before the window was missed
- **THEN** the alert names the latest such checkpoint as a way to restore a consistent state

### Requirement: Rebuilding validation state
When the state was emptied after the watchdog began observing and no complete refresh of every connector started after it, the watchdog SHALL report `ValidationConsistency` as a warning that names when and why the state was emptied, that no checkpoint restored it, and by when the next refresh is due.

#### Scenario: After a failover
- **WHEN** the job failed over without a checkpoint and no complete refresh followed yet
- **THEN** the alert is a warning that says the validation is rebuilding and when the refresh is due

#### Scenario: The refresh does not come
- **WHEN** no complete refresh followed within the TTL after the state was emptied, and the deployed statementset sets a state TTL
- **THEN** the state is inconsistent

### Requirement: Rebuilding when no state TTL is set
When the deployed statementset sets no state TTL, the warning of a rebuilding validation state SHALL instead say that no periodic refresh comes, that the Kafka Connect restarter restarts Kafka Connect when the job's state was emptied after the newest Connect pod was created, and that restarting Kafka Connect does it now, and the state SHALL NOT become inconsistent however long no refresh comes.

#### Scenario: Rebuilding without a state TTL
- **WHEN** the deployed statementset sets no state TTL, the job failed over without a checkpoint, and no complete refresh followed, long after the failover
- **THEN** the alert is a warning that the validation is rebuilding since the failover, that no periodic refresh comes, that the Kafka Connect restarter restarts Kafka Connect when the job's state was emptied after the newest Connect pod was created, and that restarting Kafka Connect does it now, and no inconsistency is raised

### Requirement: End of rebuilding
Once every connector completed a refresh that started after the state was emptied, the watchdog SHALL report the state as consistent. While a resync is marked, it SHALL report the resync instead.

#### Scenario: The refresh comes
- **WHEN** every connector completed a refresh that started after the state was emptied, and no resync is marked
- **THEN** the alert is normal and closes

#### Scenario: The refresh comes during a resync
- **WHEN** every connector completed a refresh that started after the state was emptied, while a resync is marked as running
- **THEN** the alert stays a warning that reports the resync

#### Scenario: The refresh comes without a state TTL
- **WHEN** the deployed statementset sets no state TTL and every connector completed a refresh that started after the state was emptied
- **THEN** the alert is normal and reports the state as consistent

### Requirement: Late refresh
When the deployed statementset sets a state TTL, or can't be read, and the last complete refresh of a connector started more than half the TTL plus 240 s ago (two runs of the restarter's two-minute schedule), and less than the TTL, the watchdog SHALL report `ValidationConsistency` as a warning that names the connector and when its window closes, unless it reports a resync.

#### Scenario: Overdue
- **WHEN** a connector's last complete refresh started more than half the TTL plus 240 s ago, and less than the TTL, and no resync is marked
- **THEN** the alert is a warning naming the connector and when the window closes

#### Scenario: No late refresh without a state TTL
- **WHEN** the deployed statementset sets no state TTL and a connector's last complete refresh started long ago
- **THEN** no refresh is reported as late

#### Scenario: Overdue during a resync
- **WHEN** a connector's refresh is overdue while a resync is marked as running
- **THEN** the alert reports the resync

### Requirement: Findings across runs
The watchdog SHALL keep the refreshes it saw, when the state was last emptied and an inconsistency it raised in a ConfigMap of its own, so that a gap is judged also when the Connect pods holding the log were replaced in between. It SHALL judge only what it can know: a refresh before the first run that observed the platform SHALL NOT be taken as a gap. After a span between runs longer than the gap limit it SHALL observe anew, also when the deployed statementset sets no state TTL.

#### Scenario: Installed on a running platform
- **WHEN** the watchdog runs for the first time long after the job started
- **THEN** it reports the state as consistent if the last complete refresh is within the TTL, and raises no inconsistency for the time before it observed: a gap or the age of a refresh is measured from no earlier than its first run

#### Scenario: No refresh seen yet
- **WHEN** the state was emptied before the watchdog began observing and no complete refresh is in the log
- **THEN** `ValidationConsistency` is a warning that no complete refresh was seen yet, and, when the deployed statementset sets a state TTL, the state is inconsistent once more than the TTL passed since the watchdog began observing without one

#### Scenario: A gap in the watchdog's runs
- **WHEN** the watchdog did not run for more than a quarter of the TTL of a deployed statementset that sets one
- **THEN** it observes anew from that run, as on a first run, and takes no gap from the time it did not run

#### Scenario: A gap in the watchdog's runs without a state TTL
- **WHEN** the deployed statementset sets no state TTL, the state was emptied, and the watchdog did not run for more than a quarter of `flink.ttl` while the Connect log of a refresh in between is gone
- **THEN** it observes anew from that run, and `ValidationConsistency` is a warning that no complete refresh was seen yet, not that the state is rebuilding; it raises no inconsistency

#### Scenario: A short gap without a state TTL
- **WHEN** the deployed statementset sets no state TTL and the watchdog did not run for less than a quarter of `flink.ttl`
- **THEN** it judges on as after a skipped run

#### Scenario: A refresh still in the log after a long gap without a state TTL
- **WHEN** the deployed statementset sets no state TTL, the watchdog did not run for more than a quarter of `flink.ttl`, and the Connect log still holds the last complete refresh
- **THEN** it observes anew and reports the state as consistent

#### Scenario: ConfigMap not readable
- **WHEN** the watchdog can't read its ConfigMap
- **THEN** it does not judge the consistency and posts no `ValidationConsistency`, so the alert stays as it was, and it reports `WatchdogState` as a warning that its kept state can't be read; once it can read it again, `WatchdogState` is normal

### Requirement: Connector state
The watchdog SHALL report each Debezium connector feeding the validation as `ConnectorState`: critical when the connector or one of its tasks is not `RUNNING`, a warning when the KafkaConnector does not exist, normal when all are. It SHALL read the state from the KafkaConnector resources.

#### Scenario: A failed task
- **WHEN** a connector reports `RUNNING` and its task `FAILED`
- **THEN** `ConnectorState` of that connector is critical and names both states

#### Scenario: A connector that does not exist
- **WHEN** a KafkaConnector the watchdog watches does not exist
- **THEN** `ConnectorState` of that connector is a warning that it was not found

#### Scenario: A connector that can't be read
- **WHEN** reading a KafkaConnector fails for another reason than that it does not exist
- **THEN** the watchdog posts no `ConnectorState` for it, so the alert stays as it was

#### Scenario: Running again
- **WHEN** the connector and its tasks are `RUNNING`
- **THEN** `ConnectorState` is normal and closes

### Requirement: Connector alert with a state TTL
When the deployed statementset sets a state TTL, or can't be read, the critical `ConnectorState` alert SHALL say that the Kafka Connect restarter restarts it and that the validation system must be restarted if it stays down longer than the state TTL, naming the TTL.

#### Scenario: A failed task with a state TTL
- **WHEN** the deployed statementset sets a state TTL and a connector reports `RUNNING` and its task `FAILED`
- **THEN** `ConnectorState` of that connector is critical, says that the Kafka Connect restarter restarts it and that the validation system must be restarted if it stays down longer than the state TTL, and names the TTL

### Requirement: Connector alert without a state TTL
When the deployed statementset sets no state TTL, the critical `ConnectorState` alert SHALL name no TTL and SHALL say that the restarter restarts Kafka Connect while a connector or a task is `FAILED` or `UNASSIGNED`, once the pod is older than five minutes, and that the restart re-snapshots.

#### Scenario: A failed task without a state TTL
- **WHEN** the deployed statementset sets no state TTL and a connector reports `RUNNING` and its task `FAILED`
- **THEN** `ConnectorState` of that connector is critical, names no TTL, and says that the restarter restarts Kafka Connect while a connector or a task is `FAILED` or `UNASSIGNED`

### Requirement: Kafka Connect pods
The watchdog SHALL report `ConnectPods` on `kafka-connect`: critical at the next run when kafka-connect has no running pod, normal while one runs or is starting. A pod created less than five minutes ago SHALL count as starting, and a run that sees no running or starting pod SHALL look once more after a short wait before it judges. When the pods can't be listed, it SHALL post nothing.

#### Scenario: No running pod
- **WHEN** kafka-connect has no pod, or only a pod older than five minutes whose container doesn't run
- **THEN** `ConnectPods` is critical at that run

#### Scenario: Restarted by the restarter
- **WHEN** the Connect pod was replaced less than five minutes ago and its container hasn't started yet
- **THEN** `ConnectPods` is normal

#### Scenario: Between delete and create
- **WHEN** a run sees no running or starting pod, and a new pod appears before the second look
- **THEN** `ConnectPods` is normal

#### Scenario: Running again
- **WHEN** a Connect pod runs again after the alert
- **THEN** `ConnectPods` is normal and closes

### Requirement: What a critical Connect pods alert says
When the deployed statementset sets a state TTL, or can't be read, the critical `ConnectPods` alert SHALL say that the validation system must be restarted if this lasts longer than the state TTL, naming the TTL; when it sets none, the alert SHALL name no TTL and SHALL say that nothing expires meanwhile and that a pod re-snapshots when it starts.

#### Scenario: No running pod without a state TTL
- **WHEN** the deployed statementset sets no state TTL and kafka-connect has no running pod
- **THEN** `ConnectPods` is critical, names no TTL, and says that a pod re-snapshots when it starts

### Requirement: The replaced pod-age check
The watchdog SHALL post `ResyncRecency` on `kafka-connect` as normal on every run, so that an alert of the replaced pod-age check left open from before is closed.

#### Scenario: An open alert of the replaced check
- **WHEN** a `ResyncRecency` alert on `kafka-connect` is open after the upgrade
- **THEN** the next run closes it

### Requirement: Resync in progress
While the resync marks itself as running, the watchdog SHALL report `ValidationConsistency` as a warning that the SHACL validation is degraded, a resync is in progress and the SHACL alerts are incomplete, naming the step and when the resync began. A kept inconsistency SHALL take precedence. When it writes its own state, the watchdog SHALL leave the resync's marks as they are.

#### Scenario: During a resync
- **WHEN** a resync is marked as running in a step and its time limit has not passed
- **THEN** `ValidationConsistency` is a warning that names the resync, the step and its start

#### Scenario: With a kept inconsistency
- **WHEN** a resync is marked as running while the watchdog keeps an inconsistency
- **THEN** `ValidationConsistency` stays critical as an inconsistency

#### Scenario: The marks are kept
- **WHEN** the resync changes its marks while a watchdog run is in progress
- **THEN** after that run the marks are those the resync wrote last

#### Scenario: After the resync
- **WHEN** the resync has removed its marks
- **THEN** the watchdog's next run reports `ValidationConsistency` from its own judgement

### Requirement: Failed resync
When the resync marked itself as failed, or its marked time limit has passed while it is still marked as running, the watchdog SHALL report `ValidationConsistency` as critical, naming the step and that the SHACL alerts may be incomplete or stale, until a later resync removes the marks. A kept inconsistency SHALL take precedence.

#### Scenario: Failed
- **WHEN** the resync marked itself as failed in a step
- **THEN** `ValidationConsistency` is critical and names that step and the command to run again

#### Scenario: Ended without a word
- **WHEN** the resync is still marked as running in a step after its marked time limit has passed
- **THEN** `ValidationConsistency` is critical, says that the resync did not complete in time and names that step

#### Scenario: Closed by hand
- **WHEN** an operator closes the critical alert while the failure is still marked
- **THEN** the next run raises it again

#### Scenario: A later resync completes
- **WHEN** a resync completes after a failed one
- **THEN** `ValidationConsistency` reports the watchdog's own judgement again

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

### Requirement: Core Services state
The watchdog SHALL raise `CoreServicesState` on Core Services, critical, when its `FlinkSessionJob` doesn't exist, when it has no Flink job or one that Flink doesn't know, or when that job has been in another state than `RUNNING` for more than 5 minutes. The alert SHALL name the state and say that no alerts are raised or closed meanwhile. It SHALL be normal while the job is `RUNNING`.

#### Scenario: Removed
- **WHEN** the `FlinkSessionJob` of Core Services doesn't exist
- **THEN** `CoreServicesState` is critical and says that it is missing

#### Scenario: Stopped or ended
- **WHEN** the job of Core Services has been `CANCELED`, `FAILED`, `FINISHED` or `SUSPENDED` for more than 5 minutes
- **THEN** `CoreServicesState` is critical and names that state

#### Scenario: Never started
- **WHEN** the `FlinkSessionJob` was created more than 5 minutes ago and has no Flink job
- **THEN** `CoreServicesState` is critical

#### Scenario: A job Flink doesn't know
- **WHEN** Flink answers twice, 20 seconds apart, that it doesn't know the job
- **THEN** `CoreServicesState` is critical

#### Scenario: Running again
- **WHEN** the job of Core Services is `RUNNING` after the alert
- **THEN** `CoreServicesState` is normal and closes

### Requirement: When the Core Services state isn't reported
The watchdog SHALL post no `CoreServicesState`, so that an open alert stays and none is raised, while a resync is marked as running within its time limit, while a job is in another state than `RUNNING` for up to 5 minutes, within 5 minutes of a start of the JobManager, and when Kubernetes or Flink doesn't answer.

#### Scenario: An upgrade
- **WHEN** the job of Core Services has been in another state than `RUNNING` for less than 5 minutes
- **THEN** nothing is posted

#### Scenario: The JobManager has just started
- **WHEN** the JobManager started less than 5 minutes ago and doesn't know the job of Core Services
- **THEN** nothing is posted

#### Scenario: During a resync
- **WHEN** a resync is marked as running, its time limit has not passed, and Core Services is stopped
- **THEN** nothing is posted

#### Scenario: No answer
- **WHEN** Kubernetes or Flink doesn't answer
- **THEN** nothing is posted, so the alert stays as it was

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
