# Design

## Context

**The pair.** `attributes_view` keeps the latest row per attribute as a top-1 rank. A re-sent value replaces the row, and the rank emits the withdrawal and the addition even when the two are equal except for their time. Mini-batch folds them if they reach the joins in one batch. A batch ends after 1000 records or 500 ms, whichever comes first, and either can fall between the two.

**The path.** Validation job → trigger topic → alert statement of the same job → `iff.alerts.bulk` → Core Services → `iff.alerts` → alerta-bridge → Alerta. Core Services groups the records of one alert in an event-time session window with a gap of 200 ms (`WINDOW_SIZE_MILLISECONDS`, not set by the chart), keeps the last one, and drops it when severity and text equal the last one forwarded. The alerta-bridge posts every record. Its heartbeat records in `iff.alerts.bulk` move the event time, so that the last window closes.

**Deployment.** Core Services is a session job, `upgradeMode: stateless`, without checkpoints, and reads `iff.alerts.bulk` from the latest offset. A restart therefore loses the open windows and what arrives while it is down.

### Measurements

The e2e statement set (155 operators, `classic`), rendered as for a deploy, in containers with the chart's CPU and memory; 100 times the entities of test 6 of the deploy suite; only identical re-sends after the start. A wrong interval is the time an alert in `iff.alerts.bulk` is away from its right state.

| Load | default, 1000 | default, 10,000 | highthroughput, 1000 | highthroughput, 10,000 |
|---|---|---|---|---|
| 10 bursts of 4000 records | 5 | 6 | 25 | 27 |
| backlog of 60,000 records | 4 | 13 | 32 | 26 |
| the same again | 6 | 11 | 28 | 20 |
| 50 records/s for 240 s | 7 | - | - | 25 |

Records Core Services would forward beyond the right state, calculated from the topic of the default profile:

| Quiet time | 200 ms | 500 ms | 1 s | 1.5 s | 2 s | 3 s |
|---|---|---|---|---|---|---|
| steady load | 12 | 12 | 0 | 0 | 0 | 0 |
| steady load, bursts and backlog | 29 | 24 | 6 | 2 | 0 | 0 |

With `highthroughput` the longest interval was 3.5 s, once, in a backlog.

Conflicts: the mini-batch requirement of `shacl2flink/validation-state` says that the pair SHALL be folded within the batch, which Flink does not guarantee; the delta corrects it. `shacl2flink/alert-resync` relies on the reader starting at the latest offset; the delta empties the topic instead.

## Decisions

### D1. Core Services waits for an alert to settle, with a maximum

Per alert: the first record that waits starts the maximum wait, every record restarts the quiet time, and whichever ends first forwards the newest state, if it differs from the last one forwarded. Then the next record starts a new wait.

Alternatives:
- A larger mini-batch. Rejected: measured, no gain.
- A larger session gap alone. Rejected: every record extends the session. A violating value that changes its text more often than the gap would never alert. With 200 ms this is possible today already; with 2 s it becomes likely, as many devices send a value per second.
- A fixed window. Rejected: it forwards a pair that lies across its end.
- Suppressing the pair in the validation job. It would be the cure for re-sends, but not for a changed value that keeps its verdict (test 24), and it is a new stateful operator in the core path. After 1.0.

### D2. Processing time instead of event time

The wait is measured by the clock of Core Services. A record alone is enough for its alert to go out: no later record and no heartbeat is needed to move the event time. 
When Core Services is behind, the first state of an alert it reads need not be the newest, and reading the rest can take longer than the quiet time. So a quiet time that ends while old records are being read starts again: the operator read a record within the quiet time, and that record was older than the quiet time. The maximum wait still holds. In a backlog that takes longer than 10 s to read, an intermediate state can go out; the newest follows.

The heartbeats stay as they are; Core Services goes on ignoring them.

Alternatives:
- Event time as today. Rejected: it depends on the heartbeats of another component, with their own delay, and a maximum wait would too.

### D3. 2 s and 10 s

2 s is the smallest of the tested values that forwards nothing false in the default profile, with a margin to the longest interval seen there (1.7 s). 10 s keeps a constantly changing alert at a rate an operator can follow. Price: each alert is about 2 s later. A verdict takes 1.2 to 2.4 s to `iff.alerts.bulk` in the measurement, so an alert reaches `iff.alerts` after about 3 to 5 s.

Alternatives:
- 1 s. Forwards nothing false at a steady load, but 6 records in the overload runs.
- 5 s. It would also cover the one interval of 3.5 s, and delay every alert by 5 s for it.

### D4. Look back at the start instead of checkpoints

Core Services reads `iff.alerts.bulk` from the time of its start minus 60 s, or the maximum wait plus 30 s if that is longer. The reader takes the time when it starts, so this holds after a failure inside Flink as well as after a new submission. What waited comes again and settles again. The price: an alert of the last minute may be forwarded a second time with the same state, which Alerta counts as a duplicate. If someone closed that alert in Alerta within that minute, it opens again.

The topic has to hold that time. Its `retention.ms` is 10 s today, and only the hourly segments keep records longer: after a segment is closed, its records may go when they are 10 s old. The retention becomes 120 s. The topic is small, as it holds alert changes and one heartbeat per second.

Alternatives:
- Checkpoints. They would keep the waiting alerts across failures, not across the operator's stateless restarts. The resync needs exactly the stateless restart, and the job's other windows would get state on the object store.
- The latest offset as today. Rejected: the longer wait would lose more than today.

### D5. The resync empties `iff.alerts.bulk`

With D4, a new job would read raises of the last minute, also those of a stopped validation job whose alerts the resync has just closed. The reset step empties the topic first, with the function that empties the job's topics already. Nothing else reads the topic. With a running validation, a record written after the emptying is read by the new job, because of the look-back; today it is lost if the reader is not placed yet. A running validation's unchanged raises come again with the re-snapshot, as before.

The marker in `iff.alerts` proves that the bridge has posted everything before it. It proves nothing about an alert that still waits, so the quiet period has to be longer than the maximum wait: 30 s by default, against 10 s. The script checks it.

### D6. The tests accept a pair, not a lasting change

Test 6 of the deploy suite compares the last record per verdict, and severity, text and status per alert, instead of the number of records. Test 24 of the e2e suite accepts a clear that is followed by a raise with the same text. Both print the records on failure: key, value, offset and time. The judgement is a function of its own, tested with recorded sequences: accepted ones and each kind that must fail (a changed text, an alert that stays cleared, one that stays raised).

Test 6 also says that no alert changed in Alerta. With this change that is what the platform promises for pairs within the quiet time.

## Risks / Trade-offs

- **Tests with their own timing.** `test-alerta-bulk-filter.bats` sends changes 0.5 to 1 s apart and expects each to be forwarded. Its steps have to be longer than the quiet time.
- **An alert shorter than 2 s is never seen.** That holds for a real one too. The topic `iff.alerts.bulk` still has it.
- **State per alert.** The operator keeps the last state forwarded per alert, as the filter does today, and for a waiting alert its newest record and two timers.
- **Clocks.** Records whose time lies more than the quiet time behind Core Services' clock look like a backlog. While such records keep coming, alerts wait for the maximum of 10 s instead of 2 s. Nothing is lost.
- **The calculation may be wrong.** The proof is a run of the real Core Services and alerta-bridge (tasks 1.2 and 4.1) before the change is merged.
