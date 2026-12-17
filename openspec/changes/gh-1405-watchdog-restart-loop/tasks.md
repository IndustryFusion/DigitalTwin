# Tasks

## 1. Restart loop

- [ ] 1.1 `RestartLoop` for the validation job and Core Services. Verified by one test for each scenario in `test/bats-unit/platform-watchdog-alerts.bats`, against its stand-in for Flink; the tests fail before the change.
- [ ] 1.2 `ValidationConsistency` during and after a loop. Verified there as well, with a kept inconsistency and a marked resync.
- [ ] 1.3 The restarter leaves a looping job alone. Verified in `test/bats-unit/connect-restarter-derives-ttl.bats`.
- [ ] 1.4 The helm values `watchdog.restartLoop.failovers` and `watchdog.restartLoop.window`, used by both charts. Verified by a render test.

## 2. MQTT bridge

- [ ] 2.1 `BridgeHealth` reads the bridge's log. Verified by one test for each scenario.
- [ ] 2.2 The bridge's two log lines are pinned by a unit test in `KafkaBridge`.

## 3. End to end and documentation

- [ ] 3.1 A K8s test submits a job that fails on purpose and waits for a critical `RestartLoop` with its cause, in the shard that has the watchdog's test today. Verified by the K8s tests.
- [ ] 3.2 `helm/README.md` lists the watchdog's alerts `RestartLoop` and `BridgeHealth` with their meaning and what to do.
