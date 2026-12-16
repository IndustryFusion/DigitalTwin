# Proposal

Issue: #1234, with test 24 of #1466

## Why

A value that is sent again unchanged can close a correct alert for a moment, or raise a false one. An unchanged value reaches the validation's joins as the withdrawal of the old row and the addition of the same row. Mini-batch cancels the two only when both fall into one batch. When a batch ends between them, the verdict is written as changed and then as before.

Measured with the real statement set of the e2e KMS in local containers, with the chart's CPU and memory, 500 entities and only identical re-sends:

- At a steady 50 values per second, which is normal operation, 7 alert changes in 240 s that should not exist with the default profile, 25 with `highthroughput`. Each lasts about 0.5 s; under overload up to 1.7 s, once 3.5 s.
- Every verdict was right at the end.
- A larger batch (10,000 instead of 1,000 records) does not help: the time limit of 500 ms splits the pairs as well.

Core Services forwards `iff.alerts.bulk` to `iff.alerts` after an alert has been quiet for 200 ms. So nearly all of these changes pass it, and the alerta-bridge posts every record: an operator sees alerts close and reopen. This last step follows from the code and the recorded topics; it has not been run with Core Services and Alerta yet.

## What Changes

- **Core Services waits longer before it forwards an alert**: until the alert has been quiet for 2 s, at most 10 s after the first record that waits. Then the newest state goes out, if it differs from the one forwarded last. Both limits are values of the chart.
- **A restart of Core Services loses no waiting alert**: it starts reading 60 s back instead of at the end of the topic. Today it loses what arrives while it is down. The topic's retention rises from 10 s to 120 s for it.
- **The resync empties `iff.alerts.bulk`** before it restarts Core Services, so that the look-back brings back no alert it has just closed.
- **It is specified that the last record of a verdict counts**: the trigger topic and `iff.alerts.bulk` may hold a verdict that is withdrawn and set again. Two end-to-end tests, test 6 of the deploy suite and test 24 of the e2e suite, accept such a pair, still fail on a lasting change, and print the records when they fail.

**What operators notice:** every alert, raised or closed, reaches Alerta about 2 s later than today. A state that lasts less than 2 s doesn't reach it at all.

## Capabilities

### New Capabilities

- `contracts/alert-forwarding`: how an alert gets from `iff.alerts.bulk` to `iff.alerts`.

### Modified Capabilities

- `shacl2flink/validation-state`: the mini-batch requirement says when a pair is folded; new requirement "The last record of a verdict counts".
- `shacl2flink/alert-resync`: the reset step empties `iff.alerts.bulk`; the quiet period is longer than the maximum wait.

## Impact

- Components: Core Services (`FlinkOperatorWithCoreServices`), the chart (`helm/values.yaml.gotmpl`, the Flink deployment), `shacl_resync.sh`, two bats suites and the test of the alerts filter, the documentation.
- The contract between the validation and Alerta changes in time only; the records keep their form.
- The generated SQL does not change.
- For the release notes: the delay, and what remains (below).

## Out of Scope

- Preventing the pair inside the validation job. An unchanged row that is not emitted again would cure the re-sends, with a new aggregate in the core path; it gets an issue of its own for after 1.0.
- The mini-batch settings.
- Pairs that lie further apart than the quiet time. They are rare, were seen only under overload, and still reach Alerta.
- Consumers that read the trigger topic or `iff.alerts.bulk` directly.
