## Why

Without a state TTL in the deployed statementset (since #1258), the platform watchdog takes its gap limit (a quarter of the TTL) from a placeholder TTL of 3153600000 s, about 25 years. After a long gap in its runs, or a long time without the job, it therefore never observes anew. A refresh that completed during the gap, in a Connect pod whose log is gone by the next run, is never seen, and `ValidationConsistency` can keep reporting the state as rebuilding although it was rebuilt (#1270).

## What Changes

- Without a state TTL, the gap limit is a quarter of the helm value `flink.ttl` (the value the watchdog already falls back to when the statementset can't be read; 3600 s by default, so 900 s). After a longer gap in its runs, or a longer span without the job, the watchdog observes anew, as it does with a state TTL.
- Everything else about a validation without a state TTL stays: no refresh window closes, no inconsistency is raised, no refresh is reported as late.
- After observing anew, the watchdog reads the Connect log again: a refresh still in the log makes the state consistent at once; when the log no longer holds one, `ValidationConsistency` reports that no complete refresh was seen yet instead of rebuilding.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `helm/platform-watchdog`: the requirements "Observing anew after Flink was not readable" and "Findings across runs" get a finite gap limit for a validation without a state TTL.

## Impact

- `helm/charts/alerta/templates/platform-watchdog.yaml` (the watchdog script).
- `test/bats-unit/platform-watchdog-alerts.bats`.
- No new helm value, no dependency change.
