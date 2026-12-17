# BATS tests

This folder contains the [BATS](https://github.com/bats-core/bats-core) abd [DETIK](https://github.com/bats-core/bats-detik) tests.

The tests can be executed independently by using bats framework.

e.g. `bats test-operators/*.bats`

## Outages

[`test-outages`](test-outages) stops Kafka, Scorpio and the database for real and checks that nothing is lost once they are back. It has a platform of its own in the `K8s e2e` workflow (shard `outage`), and the nightly runs it after everything else. Don't run it on a platform somebody uses.

- `outage.bash` has what the suites share: stopping and starting (the operators first, or they would bring the pods back at once), and `platform_answers`, which every test ends with, so that the next one starts from a whole platform.
- Every wait has a limit and says what is missing.
- `core-services-outage.bats` suspends Core Services while an alert is raised.
- The files run in the order of their names. `z-database-outage.bats` is the last one, as Scorpio, Keycloak and Debezium use the same database. A suite that stops less goes before it.
