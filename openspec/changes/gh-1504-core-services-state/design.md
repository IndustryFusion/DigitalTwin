# Design

## Decisions

- **Its own event, `CoreServicesState`,** on the same resource as the other
  alerts on Core Services. The alternative, one event for the state of both
  jobs, would change `StatementsetState`, which operators know.
- **The state comes from Flink** (`/jobs/<id>`), with the job id from the
  `FlinkSessionJob`. Flink also says since when the job is in that state, so
  the watchdog keeps nothing across runs.
- **5 minutes of grace** for every state but a missing `FlinkSessionJob`: an
  upgrade cancels the old job before the new one runs, and a failover takes up
  to 2 minutes of waiting. A deleted `FlinkSessionJob` is reported at once, as
  a deleted statementset is.
- **A job id that Flink doesn't know** is looked at twice, 20 seconds apart,
  and only when the JobManager started more than 5 minutes ago: a JobManager
  that has just restarted knows its jobs only after a while.
- **No alert during a resync,** which the watchdog reports on the validation
  already. A resync that failed or ran out of its time no longer counts.

## Risks

- **In a restart loop both alerts can be open:** `RestartLoop` with the cause,
  and `CoreServicesState` when a restart takes longer than the grace.
