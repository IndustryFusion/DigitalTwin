# Tasks

- [ ] 1. `CoreServicesState` in the watchdog. Verified by one test for each scenario in `test/bats-unit/platform-watchdog-alerts.bats`; they fail before the change.
- [ ] 2. The K8s test of the watchdog expects `CoreServicesState` to be normal on the installed platform, and critical for a `FlinkSessionJob` name that doesn't exist. Verified by the K8s tests.
- [ ] 3. `helm/README.md` lists the alert with its meaning and what to do.
