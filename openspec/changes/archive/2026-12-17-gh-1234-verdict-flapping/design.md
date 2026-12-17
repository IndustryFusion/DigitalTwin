# Design

## Context

**The pair.** `attributes_view` keeps the latest row per attribute as a top-1 rank. A re-sent value replaces the row, and the rank emits the withdrawal and the addition even when the two are equal except for their time. Mini-batch folds them if they reach the joins in one batch. A batch ends after 1000 records or 500 ms, whichever comes first, and either can fall between the two.

**The path.** Validation job → trigger topic → alert statement of the same job → `iff.alerts.bulk` → Core Services → `iff.alerts` → alerta-bridge → Alerta. Core Services groups the records of one alert in an event-time session window with a gap of 200 ms (`WINDOW_SIZE_MILLISECONDS`, not set by the chart), keeps the last one, and drops it when severity and text equal the last one forwarded. The alerta-bridge posts every record. Its heartbeat records in `iff.alerts.bulk` move the event time, so that the last window closes. They come once per second and are dated 2 s back, so on a quiet platform, where no other record follows, an alert waits 2.2 to 3.2 s and not 200 ms. Measured on a k3d cluster with 20 to 30 changes per rule and path: 2.6 to 2.9 s in the median for a limit and a count, of 3.8 to 4.7 s from the device or the write to Scorpio until Alerta has the alert. For an `sh:or` it is less when a pair follows the raise and its records end the wait: 3.3 and 4.7 s in all.

**Deployment.** Core Services is a session job, `upgradeMode: stateless`, without checkpoints, and reads `iff.alerts.bulk` from the latest offset. A restart therefore loses the open windows and what arrives while it is down.

### Measurements

The e2e statement set (155 operators, `classic`), rendered as for a deploy, in containers with the chart's CPU and memory; 100 times the entities of test 6 of the deploy suite; only identical re-sends after the start. Steady: 50 records/s for 400 s. Overload: 20 bursts of 4000 records and two backlogs of 60,000. A wrong interval is the time an alert in `iff.alerts.bulk` is raised or cleared although it should not be. "False" is the number of records that Core Services would forward and that change the state, for a quiet time of 200 ms / 500 ms / 750 ms / 1 s / 2 s, calculated from the recorded topic.

| default (RocksDB) | 500 ms | 250 ms | 100 ms |
|---|---|---|---|
| wrong interval steady, median / longest | 0.50 / 1.50 s | 0.30 / 0.50 s | 0.10 / 0.20 s |
| wrong interval overload, longest | 1.61 s | 1.60 s | 1.20 s |
| false, steady | 58/56/10/10/0 | 146/26/0/0/0 | 18/0/0/0/0 |
| false, overload | 78/72/48/30/0 | 102/76/54/28/0 | 107/32/18/10/0 |
| CPU steady, of 400 s | 83 s | 109 s | 129 s |
| backlog read | 1164, 1167/s | 953, 1028/s | 953, 1017/s |
| a change to `iff.alerts.bulk`, median / longest | 1.90 / 2.58 s | 1.26 / 1.63 s | 1.16 / 1.33 s |

| highthroughput (HashMap, parallelism 2) | 500 ms | 250 ms | 100 ms |
|---|---|---|---|
| wrong interval steady, median / longest | 0.50 / 2.00 s | 0.30 / 0.80 s | 0.10 / 0.47 s |
| wrong interval overload, longest | 1.59 s | 1.30 s | 0.90 s |
| false, steady | 72/70/4/4/2 | 128/46/2/0/0 | 101/0/0/0/0 |
| false, overload | 196/158/10/6/0 | 343/94/15/2/0 | 515/17/2/0/0 |
| CPU steady, of 800 s | 153 s | 207 s | 286 s |
| backlog read | 5149, 3427/s | 4872, 3220/s | 5008, 3317/s |
| a change to `iff.alerts.bulk`, median / longest | 1.71 / 2.03 s | 1.32 / 1.62 s | 1.20 / 1.31 s |

Memory is the same for all latencies: heap at most 461 of 841 MiB (default) and 2187 of 2602 MiB (`highthroughput`), and no container came near its limit.

Besides these, the text of an alert with two violated members changed its order: 4 and 7 records in the steady runs with 500 ms, 9 and 19 with 250 ms, at every quiet time from 750 ms on.

A larger batch was measured before, with the latency of 500 ms: 10,000 instead of 1000 records gave as many wrong intervals (13 and 11 against 4 and 6 in the backlogs of the default profile, 26 and 20 against 32 and 28 with `highthroughput`; these counts include changed texts).

Limits of the measurement: one run per column, so small differences mean nothing (250 ms was measured three times per profile; with a quiet time of 1 s, one false record at a steady load in one of the six runs, none in the others, 12 to 28 (default) and 2 to 4 (`highthroughput`) under overload); one package of 500 entities; the forwarding is calculated, not run.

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

The wait is measured by the clock of Core Services. A record alone is enough for its alert to go out: no later record and no heartbeat is needed to move the event time. That also ends the wait for the heartbeat, the largest part of an alert's time today.

When Core Services is behind, the first state of an alert it reads need not be the newest, and reading the rest can take longer than the quiet time. So a quiet time that ends while old records are being read starts again: the operator read a record within the quiet time, and that record was older than the quiet time. The maximum wait still holds. In a backlog that takes longer than 10 s to read, an intermediate state can go out; the newest follows.

The heartbeats stay as they are; Core Services goes on ignoring them.

Alternatives:
- Event time as today. Rejected: it depends on the heartbeats of another component, with their own delay, and a maximum wait would too.

### D3. 100 ms, no buffer timeout, 0.5 s and 10 s

A wrong verdict is corrected with a later batch, and the stages between the attributes and `iff.alerts.bulk` each have a batch of their own. So the interval is a small multiple of the latency, and a shorter latency allows a shorter wait. The time of an alert is nearly all waiting, for batches and for network buffers; the computing takes 17 to 110 ms. Flink holds a record for up to 100 ms between two operators, and a change passes many of them. With a timeout of 0 each record goes on at once.

Measured after the table above, with the same load (latency / buffer timeout / quiet time; default profile in two runs, `highthroughput` in one):

| | 500 / 100 / 200 (today, without the wait for the heartbeat) | 250 / 100 / 1000 | 100 / 0 / 500 |
|---|---|---|---|
| a limit to `iff.alerts`, median, default | 1.1 to 1.5 s | 1.8 s | 0.66 s |
| `sh:xone`, default | 1.9 to 2.1 s | 2.3 to 2.5 s | 0.76 s |
| `sh:node`, default | 2.0 to 2.1 s | 2.4 s | 0.78 s |
| SPARQL, default | 0.7 s | 1.3 s | 0.55 s |
| `sh:xone`, `highthroughput` | 1.9 s | 2.3 to 2.7 s | 0.77 s |
| false, steady 50/s for 400 s, default / `highthroughput` | 58 / 72 | 0, 0, 1 / 0 | 0, 0 / 0 |
| false, overload, default / `highthroughput` | 78 / 196 | 12 to 28 / 2 to 4 | 28, 44 / 6 |
| CPU at 50/s, cores, default / `highthroughput` | 0.21 / 0.38 | 0.24 to 0.27 / 0.46 to 0.52 | 0.33 / 0.47 |
| CPU at 400/s, default, of 1 core | 0.50 | 0.60 | 0.87, 0.89 |
| backlog, records/s, default | 1165 | 953 to 1137 | 832 to 854 |
| backlog, records/s, `highthroughput` | 3427 to 5149 | 3220 to 5104 | 1880 to 2320 |

The wait is needed with these values too: without it, and with only the check for an unchanged state, 168 and 182 false records at a steady load (default). 10 s keeps a constantly changing alert at a rate an operator can follow. Under overload some false changes remain.

Run with Core Services, the alerta-bridge and a stand-in for Alerta, default profile, false state changes posted by the old and the new Core Services beside each other: 4 and 0 at a steady load, 20 and 8 in ten bursts of 4000 records. Both had the same alerts open at the end.

The latency becomes a value of the chart, like the validation's parallelism, so an environment can trade it for throughput without a new build. The quiet time has to follow: at least four times the latency in these measurements; twice was not enough (250 ms with 500 ms).

The platform (Core Services) and the validation have a helmfile each, but both read `helm/values.yaml.gotmpl`, so each knows both values. A hook of both helmfiles compares them and prints the warning. It is no error: an environment may accept some false changes for a shorter delay.

Alternatives:
- 500 ms and 2 s. Forwards nothing false in the default profile, also under overload, and costs no CPU; but a change takes 3.9 s.
- 250 ms and 500 ms. 12 to 39 (default) and 36 to 46 (`highthroughput`) false records at a steady load.
- 250 ms, 100 ms and 1 s. Less CPU and fewer false changes under overload, but alerts come later than today. The documentation names it for installations that need the throughput.
- 250 ms without a buffer timeout. As much CPU at 400 records/s as 100 ms (0.89 of a core), and slower: the immediate hand-over costs the CPU, not the shorter batch.
- 100 ms with the buffer timeout of 100 ms. 1.2 s for an `sh:xone` up to `iff.alerts.bulk`.
- A buffer timeout of 5 ms. Nearly a core when idle, for the timers.

### D4. Look back at the start instead of checkpoints

Core Services reads `iff.alerts.bulk` from the time of its start minus the look-back time, 10 minutes by default. The reader takes the time when it starts, so this holds after a failure inside Flink as well as after a new submission. What waited comes again and settles again. The price: an alert that changed within the look-back time may be forwarded a second time with the same state, which Alerta counts as a duplicate. If someone closed that alert in Alerta within that time, it opens again.

The topic has to hold that time. Its `retention.ms` is 10 s today, and only the hourly segments keep records longer: after a segment is closed, its records may go when they are 10 s old. The retention becomes the look-back time plus 5 minutes. The topic is small, as it holds alert changes and one heartbeat per second.

An outage longer than the look-back loses the raises written before it, as every outage does today. 10 minutes cover a restart of the node or the pull of an image. A longer time costs repeated posts: every alert that changed in it goes out once more.

Alternatives:
- Starting from the last record that was finished with. It would bound the repeats and cover longer outages, but a job without checkpoints stores no position, and the position has to stay behind every alert that still waits. An issue of its own.
- Checkpoints. They would keep the waiting alerts across failures, not across the operator's stateless restarts. The resync needs exactly the stateless restart, and the job's other windows would get state on the object store.
- The latest offset as today. Rejected: the longer wait would lose more than today.

### D5. The resync empties `iff.alerts.bulk`

With D4, a new job would read raises of the last minutes, also those of a stopped validation job whose alerts the resync has just closed. The reset step empties the topic first, with the function that empties the job's topics already. Nothing else reads the topic. With a running validation, a record written after the emptying is read by the new job, because of the look-back; today it is lost if the reader is not placed yet. An unchanged raise of a validation that keeps running doesn't come again by itself: a job without a state time-to-live passes no unchanged result on. The resync therefore replaces such a job by a fresh one, as it does already, and its raises come again from there.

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
- **The CPU.** A platform near its limit with the default profile loses 28 % of its read rate, `highthroughput` about half. The shard `flink-throughput` shows whether the load of 400 records/s still passes; the latency can be raised per environment.
- **An alert shorter than 0.5 s is never seen.** That holds for a real one too. The topic `iff.alerts.bulk` still has it.
- **State per alert.** The operator keeps the last state forwarded per alert, as the filter does today, and for a waiting alert its newest record and two timers.
- **Clocks.** Records whose time lies more than the quiet time behind Core Services' clock look like a backlog. While such records keep coming, alerts wait for the maximum of 10 s instead of 0.5 s. Nothing is lost.
- **The calculation may be wrong.** The proof is a run of the real Core Services and alerta-bridge (tasks 1.2 and 4.1) before the change is merged.
