# Proposal

Issue: #1234, with test 24 of #1466

## Why

A value that is sent again unchanged can close a correct alert for a moment, or raise a false one. An unchanged value reaches the validation's joins as the withdrawal of the old row and the addition of the same row. Mini-batch cancels the two only when both fall into one batch. When a batch ends between them, the verdict is written as changed and then as before.

Measured with the real statement set of the e2e KMS in local containers, with the chart's CPU and memory, 500 entities and only identical re-sends:

- At a steady 50 values per second, which is normal operation, 31 alerts in 400 s that closed or were raised for a moment with the default profile, 37 with `highthroughput`. Most last about 0.5 s, the longest 2 s.
- Every verdict was right at the end.
- A larger batch (10,000 instead of 1,000 records) does not help: the time limit of 500 ms splits the pairs as well.
- A shorter time limit makes the wrong intervals shorter: with 250 ms at most 0.5 s (default) and 0.8 s (`highthroughput`) at a steady load, instead of 1.5 and 2 s.

Core Services forwards `iff.alerts.bulk` to `iff.alerts` after an alert has been quiet for 200 ms. So nearly all of these changes pass it, and the alerta-bridge posts every record: an operator sees alerts close and reopen. Run with the real Core Services and alerta-bridge and a stand-in for Alerta, they do arrive.

Alerts also come later than they need to. On a quiet k3d cluster an alert takes 3.3 to 4.7 s in the median, from the device or the write to Scorpio until Alerta has it. Core Services waits for 1.8 to 2.9 s of that: its 200 ms end only when a later record moves the event time, and on a quiet platform that is a heartbeat dated 2 s back.

## What Changes

- **The validation processes in batches of 100 ms** instead of 500 ms, so that a wrong verdict is corrected sooner, **and hands each record on at once** instead of holding it for up to 100 ms between two operators. Both become values of the chart.
- **Core Services waits longer before it forwards an alert**: until the alert has been quiet for 0.5 s, at most 10 s after the first record that waits. Then the newest state goes out, if it differs from the one forwarded last. Both limits are values of the chart.
- **A restart of Core Services loses no waiting alert**: it starts reading 10 minutes back, a value of the chart, instead of at the end of the topic. Today it loses what arrives while it is down. The topic's retention rises from 10 s to 15 minutes for it and follows the value.
- **The resync empties `iff.alerts.bulk`** before it restarts Core Services, so that the look-back brings back no alert it has just closed.
- **The text of an alert with several violated members gets a fixed order.** Today the members stand in the order in which their verdicts arrived, so a pair can change the text of an alert that stays open, and it goes out again. No wait helps against that.
- **It is specified that the last record of a verdict counts**: the trigger topic and `iff.alerts.bulk` may hold a verdict that is withdrawn and set again. Two end-to-end tests, test 6 of the deploy suite and test 24 of the e2e suite, accept such a pair, still fail on a lasting change, and print the records when they fail.

**What operators notice**
- An alert comes sooner than today: from the attribute's record to `iff.alerts` 0.55 to 0.8 s in the median, depending on the rule type (measured locally). On the quiet k3d cluster it is 3.2 to 4.4 s today.
- A state that lasts less than 0.5 s doesn't reach Alerta.
- After the upgrade, an alert with several violated members may go out once more, with its text in the new order.
- After a start of Core Services, every alert that changed in the 10 minutes before is posted once more. One that was closed by hand in that time opens again.

**The price:** at a steady 50 values per second 60 % more CPU for the validation job (default), 25 % (`highthroughput`). At 400 values per second the default profile uses 0.88 of its one core instead of 0.50. A backlog is read 28 % more slowly (default), about half as fast (`highthroughput`). An environment that needs the throughput, as a guide above 1500 values per second, sets 250 ms, 100 ms and a quiet time of 1 s.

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
