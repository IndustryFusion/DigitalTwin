# Proposal

Issue: #1504

## Why

Core Services is the Flink job that turns the validation's results into
alerts. When it is missing or stopped, no alert reaches Alerta and none
closes, and nothing says so. For the validation job the watchdog raises
`StatementsetState`; for Core Services there is no such check.

## What Changes

- The watchdog raises `CoreServicesState`, critical, on `core-services-job`
  when its `FlinkSessionJob` doesn't exist or its Flink job isn't running, and
  closes it when the job runs.
- A start or an upgrade of up to 5 minutes isn't reported, nor a resync, which
  restarts Core Services on purpose.

## Capabilities

### Modified Capabilities

- `helm/platform-watchdog`: two new requirements.

## Impact

- **Contract between components:** no.
- `helm/charts/alerta/templates/platform-watchdog.yaml`, `helm/README.md`.
- The watchdog's read access to the `FlinkSessionJob` comes with #1405.

## Out of Scope

- A job that fails again and again (#1405), or runs and reads nothing (#1245).
