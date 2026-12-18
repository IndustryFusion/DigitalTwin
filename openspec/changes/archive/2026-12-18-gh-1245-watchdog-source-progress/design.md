# Design

## Context

- **The watchdog's current reach:** a CronJob, every 2 minutes, on a `kubectl` image. It reads the Flink REST API (job, exceptions, checkpoints), the Connect pods' logs and its own ConfigMap, and posts to Alerta. Its Role allows get and list on pods, logs, deployments, statementsets and KafkaConnectors; it has **no** `pods/exec` and no Kafka client.
- **The reference check:** `shacl-resync` already decides whether every source has read everything. It compares each Kafka source's `currentOffset` per partition (Flink metrics `…KafkaSourceReader.topic.<t>.partition.<p>.currentOffset`, plus `pendingRecords`) with the topics' start and end offsets. It reads the offsets with `kafka-get-offsets.sh` through `kubectl exec` into the Kafka pod, with the operator's credentials.
- **The incident (#1245):** the source reported `currentOffset` -1 for 53 minutes while its partition held records. Flink's `pendingRecords` can't be relied on for this case: a source that never fetched may report no lag at all. Only the topic's own offsets show that records are waiting.

## Goals / Non-Goals

**Goals:**
- Detect a Kafka source of the validation job or of Core Services that doesn't move while its partition holds records.
- Close the alert when the source reads again.
- No false alarm for an empty partition, or for a source that is behind but moving.

**Non-Goals:**
- The cause of the freeze in #1245: a restored offset below the log start, the reset behaviour, the split assignment. That needs a reproduction on a cluster and is a follow-up.
- Repairing a stalled source automatically.
- Lag thresholds for a source that moves slowly.

## Decisions

### D1: How the watchdog reads the partitions' offsets (decided: (a), 12 December, see #1245)

**A Kafka client in the watchdog's own job.** The CronJob gets the Kafka tools beside `kubectl` (a second container or an image with both) and calls `kafka-get-offsets.sh` against the internal plain listener (`my-cluster-kafka-bootstrap:9092`). It needs no new Kubernetes privilege and no `pods/exec`, only network access to Kafka, which every bridge has. The cost is a larger image or a second container.

Rejected: (b) `pods/exec` into the Kafka pod, as `shacl-resync` does, which would give a CronJob a shell in the broker. (c) Flink's `pendingRecords` alone, which misses the #1245 case (nothing fetched, lag 0); it stays only as the fallback when the offsets can't be read.

### D2: How a stall is reported (decided: (a), 12 December, see #1245)

**Its own event, `SourceProgress`,** on the job's resource (the statementset, or `core-services`): critical, without timeout, closed when the source reads again. A stalled source isn't a TTL inconsistency. `ValidationConsistency` latches until the state is emptied and names a repair by refresh, whereas a stall ends when the source reads, and its repair is a job restart.

Rejected: (b) reporting it under `ValidationConsistency`, which would mix two lifecycles, and a stall of Core Services isn't about the validation's consistency.

### D3: The stall span and the state across runs

The watchdog keeps per job, topic and partition the last position it saw and when it last moved, in its ConfigMap, as it keeps the refresh times. A partition is stalled when it holds records after that position (end offset > max(position + 1, start offset)) and the position hasn't moved for longer than the span. The span is a helm value, `watchdog.sourceStallSpan`, default `10m`: five runs, long enough for a restore and a slow first fetch, short against the 53 minutes of the incident.

**A source that has read nothing** reports `currentOffset` -1. Measured with Flink 1.20.4: so does a healthy source that starts at the end of its topic, as many of the two jobs' sources do, and one restored from a savepoint after it had read everything, both until the next new record. Taking -1 as "everything in the partition is unread" would raise a critical alert after every deployment. So the watchdog takes the partition's end at its first sight of -1 as the position, per job id. What it can't see: records that a source should have read before that, while no new one comes.

### D4: Which sources

Both jobs' Kafka sources, found from the jobs' vertices as `shacl-resync` finds them, so a new source is covered without configuration. Core Services is included because its freeze stops every alert, as #1246 describes.

### D5: The sibling check (#1405)

#1405 is the same kind of silent failure in the same watchdog: a job that fails over again and again while it reports RUNNING. It stays a separate change, since it reads another signal (Flink's failover count and exceptions, no Kafka access). The two share one alert vocabulary: an event per kind of silent failure (`SourceProgress` here, a restart-loop event there) on the same resources (the statementset, `core-services`), critical, without timeout, and closed by the watchdog itself when the job works again. A job in a restart loop also stops its sources. While #1405's alert is open for a job, this check's stall of that job is the consequence, and its text says so.

## Risks / Trade-offs

- **[A false stall during a long restore]** → the span covers a restore and a slow first fetch. Positions are compared across runs, never within one.
- **[An unreadable metric or offset]** → the check warns that it can't assess, and neither raises nor closes, as `Flink not readable` does.
- **[Cost of a run]** → one offset read per topic and one metrics call per source vertex every 2 minutes, both small.
- **[A Java tool every 2 minutes]** → measured with the brokers' image and 60 partitions: 2.7 s, 3.0 s of CPU and 75 MiB at peak for both reads, about 2.5 % of one core; 6 s at the CPU limit of 500m. `-XX:+UseSerialGC -XX:TieredStopAtLevel=1` saves a third of the CPU. It never runs in the broker's pod, whose memory it could cost.
- **[D1 changes the job's image]** → keep `kubectl` and add the Kafka tools from the platform's own Strimzi image, or a second container sharing a volume.
