## 1. Watchdog

- [x] 1.1 Without a state TTL, derive the gap limit from a quarter of `FALLBACK_TTL` (helm `flink.ttl`); with one, a quarter of the TTL as before; `RUN_GAP` still overrides it.

## 2. Tests (`test/bats-unit/platform-watchdog-alerts.bats`)

- [x] 2.1 Without a state TTL, a gap in the runs longer than a quarter of `flink.ttl`, with the refresh's log gone: observes anew, "no refresh seen yet" instead of rebuilding, nothing critical (fails without 1.1).
- [x] 2.2 Without a state TTL, a shorter gap: no observing anew, still rebuilding.
- [x] 2.3 Without a state TTL, a long gap with the refresh still in the log: observes anew and is consistent (fails without 1.1).
- [x] 2.4 Without a state TTL, Flink unreadable for longer than a quarter of `flink.ttl`: observes anew when it answers again (fails without 1.1).
- [x] 2.5 The existing tests with and without a TTL pass unchanged.

## 3. Verification

- [x] 3.1 `bats test/bats-unit/platform-watchdog-alerts.bats` and `openspec validate --strict` pass; the end-to-end path is the K8s e2e shard that runs the watchdog (unchanged behaviour with a TTL); a gap of 15 minutes is not reproduced there, see the PR body.
