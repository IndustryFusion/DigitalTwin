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

### D1: How the watchdog reads the partitions' offsets (open — Marcel)

- **(a) A Kafka client in the watchdog's own container (recommended).** The CronJob runs a second container, or an image with both `kubectl` and the Kafka tools, which calls `kafka-get-offsets.sh` against the internal plain listener (`my-cluster-kafka-bootstrap:9092`). It needs no new Kubernetes privilege, only network access to Kafka, which every bridge has. Cost: a larger image, or a second container in the job.
- **(b) `pods/exec` into the Kafka pod, as `shacl-resync` does.** The Role gains `create` on `pods/exec`, restricted by `resourceNames` to the Kafka node pod. It reuses the existing tool, but gives a CronJob a shell in the broker: a security-relevant widening, since exec in the broker reaches all its data.
- **(c) Flink only:** report a source whose position didn't move and whose `pendingRecords` > 0. No new access at all, but it misses exactly the #1245 case, where nothing was fetched and the lag may read 0. Rejected as the only signal; it stays a fallback when the offsets can't be read.

### D2: How a stall is reported (open — Marcel)

- **(a) Its own event (recommended):** `SourceProgress` on the job's resource (the statementset, or `core-services`), critical, without timeout, closed when the source reads again. A stalled source isn't a TTL inconsistency: `ValidationConsistency` latches until the state is emptied and names a repair by refresh. A stall ends when the source reads, and needs a job restart.
- **(b) Under `ValidationConsistency`:** critical while stalled. Operators already watch it. But it mixes two lifecycles, and a stall of Core Services isn't about the validation's consistency.

### D3: The stall span and the state across runs

The watchdog keeps per job, topic and partition the last position it saw and when it last moved, in its ConfigMap, as it keeps the refresh times. A partition is stalled when it holds records after that position (end offset > max(position + 1, start offset)) and the position hasn't moved for longer than the span. The span is a helm value, `watchdog.sourceStallSpan`, default `10m`: five runs, long enough for a restore and a slow first fetch, short against the 53 minutes of the incident.

### D4: Which sources

Both jobs' Kafka sources, found from the jobs' vertices as `shacl-resync` finds them, so a new source is covered without configuration. Core Services is included because its freeze stops every alert, as #1246 describes.

## Risks / Trade-offs

- **[A false stall during a long restore]** → the span covers a restore and a slow first fetch. Positions are compared across runs, never within one.
- **[An unreadable metric or offset]** → the check warns that it can't assess, and neither raises nor closes, as `Flink not readable` does.
- **[Cost of a run]** → one offset read per topic and one metrics call per source vertex every 2 minutes, both small.
- **[D1 (a) changes the job's image]** → keep `kubectl` and add the Kafka tools from the platform's own Strimzi image, or a second container sharing a volume.
