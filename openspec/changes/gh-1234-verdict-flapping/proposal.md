# Proposal

Issue: #1234, with test 24 of #1466

## Why

A value that is sent again unchanged can close a correct alert for a moment, or raise a false one. An unchanged value reaches the validation's joins as the withdrawal of the old row and the addition of the same row. Mini-batch cancels the two only when both fall into one batch. When a batch ends between them, the verdict is written as changed and then as before.

Measured with the real statement set of the e2e KMS in local containers, with the chart's CPU and memory, 500 entities and only identical re-sends:

- At a steady 50 values per second, which is normal operation, 31 alerts in 400 s that closed or were raised for a moment with the default profile, 37 with `highthroughput`. Most last about 0.5 s, the longest 2 s.
- Every verdict was right at the end.
- A larger batch (10,000 instead of 1,000 records) does not help: the time limit of 500 ms splits the pairs as well.
- A shorter time limit makes the wrong intervals shorter: with 250 ms at most 0.5 s (default) and 0.8 s (`highthroughput`) at a steady load, instead of 1.5 and 2 s.

Core Services forwards `iff.alerts.bulk` to `iff.alerts` after an alert has been quiet for 200 ms. So nearly all of these changes pass it, and the alerta-bridge posts every record: an operator sees alerts close and reopen. This last step follows from the code and the recorded topics; it has not been run with Core Services and Alerta yet.

## What Changes

- **The validation processes in batches of 250 ms** instead of 500 ms, so that a wrong verdict is corrected sooner. The latency becomes a value of the chart.
- **Core Services waits longer before it forwards an alert**: until the alert has been quiet for 1 s, at most 10 s after the first record that waits. Then the newest state goes out, if it differs from the one forwarded last. Both limits are values of the chart.
- **A restart of Core Services loses no waiting alert**: it starts reading 60 s back instead of at the end of the topic. Today it loses what arrives while it is down. The topic's retention rises from 10 s to 120 s for it.
- **The resync empties `iff.alerts.bulk`** before it restarts Core Services, so that the look-back brings back no alert it has just closed.
- **The text of an alert with several violated members gets a fixed order.** Today the members stand in the order in which their verdicts arrived, so a pair can change the text of an alert that stays open, and it goes out again. No wait helps against that.
- **It is specified that the last record of a verdict counts**: the trigger topic and `iff.alerts.bulk` may hold a verdict that is withdrawn and set again. Two end-to-end tests, test 6 of the deploy suite and test 24 of the e2e suite, accept such a pair, still fail on a lasting change, and print the records when they fail.

**What operators notice**
- An alert takes about as long as today, 2.3 s instead of 2.1 s (default) and 1.9 s (`highthroughput`) in the median: the shorter batches save most of what the longer wait costs.
- A state that lasts less than 1 s doesn't reach Alerta.
- After the upgrade, an alert with several violated members may go out once more, with its text in the new order.

**The price:** about a third more CPU for the validation job at a steady load, and with the default profile a backlog is read 12 to 18 % more slowly. Memory is unchanged. An environment that needs the throughput can raise the latency, and should raise the quiet time with it.

## Capabilities

### New Capabilities

- `contracts/alert-forwarding`: how an alert gets from `iff.alerts.bulk` to `iff.alerts`.

### Modified Capabilities

- `shacl2flink/validation-state`: the mini-batch requirement has the new latency and says when a pair is folded; new requirements "The last record of a verdict counts" and "The text of an alert with several members has a fixed order".
- `shacl2flink/alert-resync`: the reset step empties `iff.alerts.bulk`; the quiet period is longer than the maximum wait.

## Impact

- Components: Core Services (`FlinkOperatorWithCoreServices`), the chart (`helm/values.yaml.gotmpl`, the Flink deployment), `shacl_resync.sh`, two bats suites and the test of the alerts filter, the documentation.
- The contract between the validation and Alerta changes in time only; the records keep their form.
- The generated SQL changes in the two places that join the texts of members. shacl2flink's generator, its SQL tests and the chart of the validation are affected.
- For the release notes: the CPU, the text order, the delay, and what remains (below).

## Out of Scope

- Preventing the pair inside the validation job. An unchanged row that is not emitted again would cure the re-sends, with a new aggregate in the core path; it gets an issue of its own for after 1.0.
- The size of the mini-batch.
- Pairs that lie further apart than the quiet time. They are rare, were seen only under overload, and still reach Alerta.
- Consumers that read the trigger topic or `iff.alerts.bulk` directly.
