# Proposal

Issue: #1417

## Why

A client with the right to create subscriptions names the endpoint the
context broker notifies, and the broker connects to it from inside the
cluster. Today the platform doesn't limit where those connections may go. The
role `Subscriber` (#1414) is meant for managing subscriptions and nothing
else, so the platform has to decide which targets the broker reaches, not the
subscription.

Decided on the issue: for 1.0 a NetworkPolicy on the broker's pod. An
allowlist inside the broker, which refuses such a subscription with `400`,
follows after 1.0 (#1433).

## What Changes

- **A NetworkPolicy for the broker's outgoing connections**, in the broker's
  chart and on in every environment. The broker reaches the platform services
  it needs, the configured notification targets and everything outside the
  cluster. It reaches no other pod, no other Service and not the cloud
  metadata address.
- **Values:** the cluster's pod, Service and node ranges, further blocked
  addresses, and the notification targets inside the cluster. XANA's backend
  is one by default.
- **Broker contract:** a notification to a target that isn't allowed is never
  delivered. The subscription is still accepted (`201`); the broker counts the
  failure, and other subscriptions aren't affected.
- **Documentation:** what stays reachable, how an installation sets its own
  ranges and targets, what an operator sees, and that a cluster whose network
  plugin doesn't enforce NetworkPolicies gets no protection.

An installation that notifies a service of its own inside the cluster must
name it in the values before the upgrade. Otherwise its notifications stop.

## Capabilities

### New Capabilities

- `helm/context-broker-egress`: where the context broker's pod may connect to,
  which values decide it, and what it depends on.

### Modified Capabilities

- `contracts/context-broker`: "Subscriptions and notifications" covers allowed
  targets; two new requirements state which targets those are and how a failed
  notification shows.

## Impact

- **helm:** the chart `scorpio` (a template, values), `values.yaml.gotmpl`,
  comments in `environment/production.yaml` and `environment/oep.yaml`, the
  chart's README and `helm/README.md`.
- **Contract between components:** yes, `contracts/context-broker`.
- **Subscribers:** MQTT notifications through the platform's broker, XANA's
  backend and endpoints outside the cluster work as before.
- **Tests:** the render tests, a new end-to-end suite in `test/bats/test-scorpio`,
  and the broker contract test.

## Out of Scope

- Refusing the subscription with `400`: #1433, after 1.0.
- Who may create subscriptions: `Subscriber`, unchanged.
- The broker's incoming connections, and the policies of other components.
- Addresses outside the cluster that an installation wants to protect, such as
  its company network. It can add them to the blocked addresses.
