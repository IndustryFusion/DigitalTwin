## ADDED Requirements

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
