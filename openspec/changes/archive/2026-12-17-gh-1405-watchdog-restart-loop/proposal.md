# Proposal

Issues: #1405, and the reporting part of #1499

## Why

Two states stop the platform's work while every pod and job looks healthy:

- A Flink job that fails and restarts again and again keeps its state
  `RUNNING`. Nobody is told, and the Kafka Connect restarter keeps refreshing
  a job that can't run.
- The MQTT bridge runs without a Kafka producer. It has to stay `Ready`, as
  the same pod answers EMQX's authentication, so its health check can't show
  it.

## What Changes

- **Restart loop:** the watchdog raises `RestartLoop`, critical, for the
  validation job and for Core Services when a job failed over at least 3 times
  within 10 minutes. The alert names the job, the number of restarts and the
  newest root cause. It closes when the job has been `RUNNING` for 10 minutes
  without a failover, or was stopped or removed on purpose. Both numbers are
  helm values.
- **While it lasts,** `ValidationConsistency` doesn't ask for a refresh, and
  the Kafka Connect restarter doesn't restart Kafka Connect for that job.
- **Bridge without a producer:** `BridgeHealth` of the MQTT bridge is critical
  while its log says that it can't connect its Kafka producer.

## Capabilities

### Modified Capabilities

- `helm/platform-watchdog`: four new requirements.

## Impact

- **Contract between components:** no.
- `helm/charts/alerta/templates/platform-watchdog.yaml`,
  `helm/charts/kafka/templates/connect-restarter.yaml`,
  `helm/values.yaml.gotmpl`, `helm/README.md`.
- No new Kubernetes privilege for the watchdog: it may read pods' logs already.
  It gets read access to the `FlinkSessionJob` of Core Services.

## Out of Scope

- A job that reads nothing while it runs: #1245, approved, implemented next.
- Repairing such a job.
- An alert that Core Services is missing or stopped; for the validation,
  `StatementsetState` says so today.
- XANA's Flink page: an issue of its own once this is in.
