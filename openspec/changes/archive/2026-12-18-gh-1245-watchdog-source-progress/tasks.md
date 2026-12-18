## 1. Tests first (fail on main)

- [x] 1.1 In `test/bats-unit/platform-watchdog-alerts.bats`, extend the stub Flink REST with the jobs' source vertices and their `currentOffset` metrics, and add a stub of the offset reads per topic and partition (start and end). Verified: the stub answers as the real Flink metric names do (`…KafkaSourceReader.topic.<t>.partition.<p>.currentOffset`).
- [x] 1.2 One test per scenario of the delta's *Source progress*: nothing read after a restore, a source that stops moving, behind but moving, a partition without records, shorter than the span, the source reads again, Core Services, offsets not readable. Verified: each fails on main.

## 2. The check

- [x] 2.1 Find the Kafka source partitions of the validation job and of Core Services from their vertices, as `shacl-resync` does. Verified: a test with two sources and two partitions each.
- [x] 2.2 Read the partitions' start and end offsets with the Kafka client in the watchdog's job (D1), against `my-cluster-kafka-bootstrap:9092`. Verified: a test of the unreadable case.
- [x] 2.3 Keep per job, topic and partition the last position and when it last moved in the watchdog's ConfigMap; judge the stall against `watchdog.sourceStallSpan` (default `10m`). Verified: the span tests of 1.2.
- [x] 2.4 Post and close the alert as its own event `SourceProgress` on the job's resource (D2). Verified: the raise and close tests of 1.2.

## 3. Chart and access

- [x] 3.1 The access of D1: the Kafka tools in the watchdog's job (a second container or one image with `kubectl`). Verified: `bats test/bats-unit`, and the rendered chart's Role gains no rule (no `pods/exec`).
- [x] 3.2 The value `watchdog.sourceStallSpan` in the chart's values, documented next to the watchdog's other values.

## 4. End to end

- [x] 4.1 In `test/bats/test-jobs/platform-watchdog.bats` (K8s): the watchdog reports no stall on a healthy platform, and no stall for a job on a quiet topic with older records, and, once a job stops reading, a critical stall naming its partition. Verified: the test passes in the jobs shard.

## 5. Docs and PR

- [x] 5.1 The watchdog's documentation names the new alert, what it means and the repair (restart the job; see #1245 for the cause).
- [x] 5.2 The PR states that the cause of #1245's freeze is a follow-up, and links #1246.
