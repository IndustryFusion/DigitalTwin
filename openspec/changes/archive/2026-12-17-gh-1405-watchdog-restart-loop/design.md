# Design

## Decisions

- **The failovers come from Flink's exception history**
  (`/jobs/<id>/exceptions`), which the watchdog reads already: one entry for
  each failover, with its time and cause. No state across runs is needed:
  the history tells whether the job was in a loop, and Flink's time stamp of
  the state `RUNNING` since when it runs.
  Alternative: the metric `numRestarts`, a running total without times or
  causes.
- **Flink keeps 16 entries.** When all of them are within the window, the
  alert says "at least 16".
- **3 failovers within 10 minutes** (decided 14 December, see #1405). Flink
  waits up to 2 minutes between restarts here, so a job that fails soon after
  its start is found. A single failover, as after a lost TaskManager, isn't a
  loop.
- **Closing needs a job that ran for a whole window.** "No new failover" isn't
  enough: a job that is `FAILED` or stays in `RESTARTING` has none either.
  Between the two, with neither a loop nor a whole window of `RUNNING`, the
  watchdog posts nothing, so an open alert stays and none is raised.
- **Stopped on purpose closes the alert.** It has no timeout, so it would stay
  for ever otherwise. A missing statementset or `FlinkSessionJob` counts only
  when Kubernetes answers "not found", not when it doesn't answer.
- **The cause is the deepest `Caused by`** of the newest entry, its first line
  only, shortened to 300 characters.
- **`ValidationConsistency` takes its existing way for a job it can't judge,**
  with the restart loop as the reason. So a kept inconsistency stays, and
  after the loop the watchdog judges from the last failover on.
- **The bridge's log is the signal** for the missing producer. The bridge
  logs each failed attempt and each connection; attempts follow each other
  within a minute. The watchdog looks at the last 3 minutes and takes the
  later of the two lines. Alternatives: the readiness, which would cut off
  EMQX's authentication; a status address of the bridge, a new interface for
  one line.

## Risks

- **A restart of the JobManager empties the history.** An open alert stays, as
  the job hasn't run for the window yet. One that isn't open yet is raised 3
  failovers later.
- **A slow loop isn't found:** with the defaults, a job that runs for more than
  about 5 minutes between two failovers never has 3 within 10 minutes. A
  longer window finds it, and then closes later.
- **The bridge's log lines are an interface now.** A unit test in the bridge
  pins them.
