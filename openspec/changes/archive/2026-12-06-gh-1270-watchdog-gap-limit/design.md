## Context

The watchdog keeps what it saw (refreshes, the last emptying of the state, an inconsistency) in a ConfigMap, and measures windows across runs. When it did not run, or could not read the job, for longer than a quarter of the TTL, it can't know what happened in between (a Connect pod and its log may have come and gone) and observes anew: it forgets the refreshes it saw and starts as on a first run. Without a state TTL the TTL is a placeholder of about 25 years, so that no window ever closes; the gap limit derived from it is effectively infinite.

## Goals / Non-Goals

**Goals:** a finite gap limit without a state TTL; no other change to the judgement without a TTL.

**Non-Goals:** periodic refreshes without a TTL; a helm value of its own for the gap limit.

## Decisions

### D1: A quarter of `flink.ttl`
The watchdog already receives `flink.ttl` as `FALLBACK_TTL` for a statementset it can't read. A quarter of it is the limit the same deployment would have with a TTL, so a cluster that switches between both keeps one gap limit. Alternatives: a fixed value (one more constant that does not follow the deployment), or a new helm value (more configuration for a corner case). The test override `RUN_GAP` stays.

### D2: Observing anew without a TTL reports what it can know
Observing anew forgets the refreshes seen so far. With the Connect pod unchanged, its log still holds the last refresh, and the next judgement finds it: the state is consistent at once. When the log no longer holds one, the watchdog reports "no complete refresh seen yet" (the warning that exists for a validation without a TTL and already names the restart of kafka-connect) instead of a stale "rebuilding". Without a TTL nothing becomes inconsistent from not seeing a refresh.

## Risks / Trade-offs

- [A healthy validation reports "no refresh seen yet" after a long gap in which the Connect pods were replaced] → a replaced Connect pod re-snapshots, so its own log normally holds a refresh; otherwise restarting kafka-connect, which the warning names, ends it.
