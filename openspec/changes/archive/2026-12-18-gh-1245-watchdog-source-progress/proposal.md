## Why

After a checkpoint restore, the validation job's `constraint_trigger_table` source read nothing for 53 minutes while its topic had records (#1245). Every task was RUNNING and checkpoints completed, so the alerts that depend on it stayed frozen, and nothing reported it. The watchdog judges the validation's state against the TTL, but never whether each source actually reads. A silent freeze is worse than a visible restart. This change ships the detection; the cause of the freeze is analysed separately, since it needs a reproduction on a cluster.

## What Changes

- **The new check:** the watchdog compares, for every Kafka source partition of the validation job and of Core Services, what the job has read (`currentOffset` from the Flink REST metrics) with what the topic holds (its start and end offsets).
- **When a partition counts as stalled:** it holds records the job hasn't read, and the job's position hasn't moved across consecutive runs for longer than a configurable span (default 10 minutes). The watchdog then reports a critical alert, its own event `SourceProgress`, naming the job, the topic, the partition, the position and the records left.
- **When it isn't stalled:** a source that is behind but moving, or a partition without records, is not reported.
- **Closing the alert:** it closes once the source reads again.
- **Not assessable:** when the offsets or the metrics can't be read, the check reports that it can't assess the sources, as `Flink not readable` does, and raises nothing.

## Capabilities

### New Capabilities

### Modified Capabilities
- `helm/platform-watchdog`: a new requirement, *Source progress*, that each Kafka source of the validation job and of Core Services reads while its topic has records.

## Impact

- `helm/charts/alerta/templates/platform-watchdog.yaml`: the check, its state in the watchdog's ConfigMap, the stall span as a value, and a Kafka client in the watchdog's job to read the offsets (no new Kubernetes privilege).
- `test/bats-unit/platform-watchdog-alerts.bats`: the scenarios against the stub Flink REST and a stub of the offset reads.
- No change to the validation job, Core Services or Kafka.
- Sibling: #1405, a job in a restart loop, is a separate change in the same watchdog with the same alert vocabulary.
