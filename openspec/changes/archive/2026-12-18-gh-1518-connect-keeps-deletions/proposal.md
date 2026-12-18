# Proposal

## Why

While Kafka Connect or one of its Debezium tasks is down, Scorpio goes on writing to its database. When the task starts again, every change of that time is skipped (#1518):

- an entity deleted meanwhile is never reported as deleted: the validation and the history keep it, and its alerts stay open;
- values written meanwhile are missing in the history; only the newest one arrives with the snapshot.

It happens at every restart of Connect: an upgrade, a lost node, a pod out of memory, the CronJob `kafka-connect-restart`, Strimzi restarting a failed task (#1516), `make flink-deploy` and the resync.

The cause: the connectors run with `snapshot.mode: always`. After the snapshot, Debezium streams from the snapshot's position, not from the one the replication slot kept, so the slot's changes of the downtime are passed over. Measured with the platform's connector image (Debezium 3.1.3): after a restarted task and after a restarted worker, a deletion made meanwhile never arrived, and of three values of one attribute only the last.

## What Changes

- The two Debezium connectors start with a snapshotter of our own, `always_from_slot`: like `always`, a complete snapshot at every start, but first everything the replication slot kept since the last stored position. Debezium supports this as its custom snapshot mode; the class is 15 lines and only answers one question differently.
- The connector image builds and contains the class.
- A heartbeat: each connector updates one row of a table `debezium_heartbeat` in its database every 5 seconds. Without it the catch-up after a restart waits for the next change of that database, and the knowledge's database is mostly quiet (found while implementing; measured below). A helm hook Job of the kafka release creates the table on every install and upgrade; the platform watchdog reports a connector whose heartbeat fails.
- Two topics for the heartbeat records, kept for an hour.
- The scripts and CronJobs that restart Connect for a complete snapshot work as they do; the watchdog reads the snapshot's log lines as before, and also the heartbeat's errors.

## Capabilities

### New Capabilities
- `helm/change-capture`: what the Debezium connectors pass on from Scorpio's and the knowledge's tables after a restart: the changes of the downtime, then a complete snapshot.

### Modified Capabilities
<!-- none -->

## Impact

- `DebeziumPostgresConnector/`: a build stage and the class. `helm/charts/kafka`: the connectors' settings, the heartbeat topics and the Job. The platform watchdog: one more cause for `ConnectorState`.
- The database writes one row every 5 seconds in each of the two databases, about 17,000 updates a day each, of one small row: negligible next to what Scorpio writes, and vacuum keeps the table at one row.
- After a restart, consumers get the changes of the downtime in their order and then the snapshot. The bridges and the views already take repeated records.
- How long the database keeps the log for the slot while Connect is down is unchanged: it keeps it today as well.
