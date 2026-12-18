## 1. Snapshotter

- [ ] 1.1 The class `always_from_slot` in `DebeziumPostgresConnector/`, with the Foundation's licence header, and a stage of its Dockerfile that compiles it against the plugin's jars and adds the jar with its service entry.
- [ ] 1.2 A check in the image build that the plugin finds the snapshot mode by its name.
- [ ] 1.3 Both KafkaConnectors use `snapshot.mode: custom` with `snapshot.mode.custom.name: always_from_slot`; a render test pins it.

## 2. Heartbeat

- [ ] 2.1 Both connectors update `debezium_heartbeat` every 5 s (`heartbeat.interval.ms`, `heartbeat.action.query`, `topic.heartbeat.prefix`).
- [ ] 2.2 The KafkaTopics `__debezium-heartbeat.iff` and `__debezium-heartbeat.iff.ngsild`, retention one hour.
- [ ] 2.3 The helm hook Job `debezium-heartbeat-tables`: idempotent, both databases, the grant, fails the release when it can't.
- [ ] 2.4 The watchdog raises `ConnectorState` critical for a connector whose heartbeat fails, from the Connect log; a unit test that fails without it.

## 3. Tests

- [ ] 3.1 In `Build`, with containers: the platform's connector image, Kafka and Postgres; a deletion and changes while a task is failed and while the worker is stopped arrive after the restart, then the snapshot. Fails with `always`. Also: the heartbeat table set up by the Job's rendered script, run twice; the heartbeat topics; no heartbeat in the platform's topics; the snapshot after a restart in a quiet database.
- [ ] 3.2 K8s, outage shard: Kafka Connect stopped, an entity deleted and another changed in Scorpio, Connect started: the deletion and the values are in `iff.ngsild.attributes` and in the history. Run once without the change, to show it catches the defect.
- [ ] 3.3 The suites of the resync and the deployment pass unchanged.

## 4. Documentation

- [ ] 4.1 `helm/README.md`, the Debezium section: what a restart passes on, the heartbeat and its Job, and the rollback.
- [ ] 4.2 A follow-up issue for `when_needed` with a signal after 1.0.
