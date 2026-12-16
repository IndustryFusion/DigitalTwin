# Design

## Context

**The pair.** `attributes_view` keeps the latest row per attribute as a top-1 rank. A re-sent value replaces the row, and the rank emits the withdrawal and the addition even when the two are equal except for their time. Mini-batch folds them if they reach the joins in one batch. A batch ends after 1000 records or 500 ms, whichever comes first, and either can fall between the two.

**The path.** Validation job → trigger topic → alert statement of the same job → `iff.alerts.bulk` → Core Services → `iff.alerts` → alerta-bridge → Alerta. Core Services groups the records of one alert in an event-time session window with a gap of 200 ms (`WINDOW_SIZE_MILLISECONDS`, not set by the chart), keeps the last one, and drops it when severity and text equal the last one forwarded. The alerta-bridge posts every record. Its heartbeat records in `iff.alerts.bulk` move the event time, so that the last window closes.

**Deployment.** Core Services is a session job, `upgradeMode: stateless`, without checkpoints, and reads `iff.alerts.bulk` from the latest offset. A restart therefore loses the open windows and what arrives while it is down.

### Measurements

The e2e statement set (155 operators, `classic`), rendered as for a deploy, in containers with the chart's CPU and memory; 100 times the entities of test 6 of the deploy suite; only identical re-sends after the start. Steady: 50 records/s for 400 s. Overload: 20 bursts of 4000 records and two backlogs of 60,000. A wrong interval is the time an alert in `iff.alerts.bulk` is raised or cleared although it should not be. "False" is the number of records that Core Services would forward and that change the state, for a quiet time of 200 ms / 500 ms / 750 ms / 1 s / 2 s, calculated from the recorded topic.

| default (RocksDB) | 500 ms | 250 ms | 100 ms |
|---|---|---|---|
| wrong interval steady, median / longest | 0.50 / 1.50 s | 0.30 / 0.50 s | 0.10 / 0.20 s |
| wrong interval overload, longest | 1.61 s | 1.60 s | 1.20 s |
| false, steady | 34/33/5/5/0 | 94/18/0/0/0 | 13/0/0/0/0 |
| false, overload | 55/51/32/20/0 | 67/46/32/17/0 | 73/20/12/7/0 |
| CPU steady, of 400 s | 83 s | 109 s | 129 s |
| backlog read | 1164, 1167/s | 953, 1028/s | 953, 1017/s |
| a change to `iff.alerts.bulk`, median / longest | 1.90 / 2.58 s | 1.26 / 1.63 s | 1.16 / 1.33 s |

| highthroughput (HashMap, parallelism 2) | 500 ms | 250 ms | 100 ms |
|---|---|---|---|
| wrong interval steady, median / longest | 0.50 / 2.00 s | 0.30 / 0.80 s | 0.10 / 0.47 s |
| wrong interval overload, longest | 1.59 s | 1.30 s | 0.90 s |
| false, steady | 39/38/2/2/1 | 74/30/1/0/0 | 54/0/0/0/0 |
| false, overload | 108/87/5/3/0 | 183/54/10/1/0 | 274/10/1/0/0 |
| CPU steady, of 800 s | 153 s | 207 s | 286 s |
| backlog read | 5149, 3427/s | 4872, 3220/s | 5008, 3317/s |
| a change to `iff.alerts.bulk`, median / longest | 1.71 / 2.03 s | 1.32 / 1.62 s | 1.20 / 1.31 s |

Memory is the same for all latencies: heap at most 461 of 841 MiB (default) and 2187 of 2602 MiB (`highthroughput`), and no container came near its limit.

Besides these, the text of an alert with two violated members changed its order: 4 and 7 records in the steady runs with 500 ms, 9 and 19 with 250 ms, at every quiet time from 750 ms on.

A larger batch was measured before, with the latency of 500 ms: 10,000 instead of 1000 records gave as many wrong intervals (13 and 11 against 4 and 6 in the backlogs of the default profile, 26 and 20 against 32 and 28 with `highthroughput`; these counts include changed texts).

Limits of the measurement: one run per column, so small differences mean nothing (the chosen latency is repeated, task 4.3); one package of 500 entities; the forwarding is calculated, not run.

Conflicts: the mini-batch requirement of `shacl2flink/validation-state` says that the pair SHALL be folded within the batch, which Flink does not guarantee; the delta corrects it. `shacl2flink/alert-resync` relies on the reader starting at the latest offset; the delta empties the topic instead.

## Decisions

### D1. Core Services waits for an alert to settle, with a maximum

Per alert: the first record that waits starts the maximum wait, every record restarts the quiet time, and whichever ends first forwards the newest state, if it differs from the last one forwarded. Then the next record starts a new wait.

Alternatives:
- A larger mini-batch. Rejected: measured, no gain.
- A shorter latency alone. Rejected: it makes the intervals shorter, not fewer; they still pass the 200 ms of today.
- A larger session gap alone. Rejected: every record extends the session. A violating value that changes its text more often than the gap would never alert. With 200 ms this is possible today already; with 1 s it becomes likely, as many devices send a value per second.
- A fixed window. Rejected: it forwards a pair that lies across its end.
- Suppressing the pair in the validation job. It would be the cure for re-sends, but not for a changed value that keeps its verdict (test 24), and it is a new stateful operator in the core path. After 1.0.

### D2. Processing time instead of event time

The wait is measured by the clock of Core Services. A record alone is enough for its alert to go out: no later record and no heartbeat is needed to move the event time. 
When Core Services is behind, the first state of an alert it reads need not be the newest, and reading the rest can take longer than the quiet time. So a quiet time that ends while old records are being read starts again: the operator read a record within the quiet time, and that record was older than the quiet time. The maximum wait still holds. In a backlog that takes longer than 10 s to read, an intermediate state can go out; the newest follows.

The heartbeats stay as they are; Core Services goes on ignoring them.

Alternatives:
- Event time as today. Rejected: it depends on the heartbeats of another component, with their own delay, and a maximum wait would too.

### D3. 250 ms, 1 s and 10 s

A wrong verdict is corrected with a later batch, and the stages between the attributes and `iff.alerts.bulk` each have a batch of their own. So the interval is a small multiple of the latency, and a shorter latency allows a shorter wait. With 250 ms and 1 s, nothing false is forwarded at a steady load in either profile. Under overload some remain: 17 records in all overload runs of the default profile, 1 of `highthroughput`.

In total a change takes 2.3 s in the median, against 2.1 s (default) and 1.9 s (`highthroughput`) today. 10 s keeps a constantly changing alert at a rate an operator can follow.

The latency becomes a value of the chart, like the validation's parallelism, so an environment can trade it for throughput without a new build. The quiet time has to follow: at least four times the latency in these measurements; twice was not enough (250 ms with 500 ms).

The platform (Core Services) and the validation have a helmfile each, but both read `helm/values.yaml.gotmpl`, so each knows both values. A hook of both helmfiles compares them and prints the warning. It is no error: an environment may accept some false changes for a shorter delay.

Alternatives:
- 500 ms and 2 s. Forwards nothing false in the default profile, also under overload, and costs no CPU; but a change takes 3.9 s.
- 250 ms and 500 ms. 18 and 30 false records at a steady load.
- 100 ms and 500 ms. As good, and 0.6 s faster; but 55 % and 87 % more CPU at a steady load, and many more records in the trigger topic.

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

### D7. The members' texts are sorted

Flink's aggregate that joins the texts takes them in the order of arrival. The array functions that the SPARQL alerts use give each distinct text once, sorted; they replace it in both places that join member texts. When no member has a text, the result stays empty as today, and the name of the constraint stands in. SQLite sorts in one of the two places already and gets the same order in the other. The form of the joined text stays as it is in each.

After the upgrade, an alert whose members stood in another order gets a new text and goes out once more. The resync compares no texts and needs no change.

Alternatives:
- A wait. Measured: it does not help, as the new order is a lasting change of the text.
- A fixed position per member, as the node checks have. It needs the largest number of members in the SQL; the sorted array does not.

## Risks / Trade-offs

- **Tests with their own timing.** `test-alerta-bulk-filter.bats` sends changes 0.5 to 1 s apart and expects each to be forwarded. Its steps have to be longer than the quiet time.
- **The CPU.** A platform near its limit with the default profile loses 12 to 18 % of its read rate. The shard `flink-throughput` shows whether the load of 400 records/s still passes; the latency can be raised per environment.
- **An alert shorter than 1 s is never seen.** That holds for a real one too. The topic `iff.alerts.bulk` still has it.
- **State per alert.** The operator keeps the last state forwarded per alert, as the filter does today, and for a waiting alert its newest record and two timers.
- **Clocks.** Records whose time lies more than the quiet time behind Core Services' clock look like a backlog. While such records keep coming, alerts wait for the maximum of 10 s instead of 1 s. Nothing is lost.
- **The calculation may be wrong.** The proof is a run of the real Core Services and alerta-bridge (tasks 1.2 and 4.1) before the change is merged.
