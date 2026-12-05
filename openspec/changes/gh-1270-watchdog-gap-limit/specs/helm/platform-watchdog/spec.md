## MODIFIED Requirements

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
