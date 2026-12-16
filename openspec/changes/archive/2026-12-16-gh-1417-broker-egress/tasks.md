# Tasks

## 1. The policy

- [x] 1.1 The chart `scorpio` renders a NetworkPolicy for the broker's outgoing connections with the allowed targets of the design. Verified by `test/bats-unit/scorpio-egress-policy.bats`: the pod it selects, every rule's peers and ports, no rule without a peer, and the open rule's exceptions.
- [x] 1.2 Values `aaio.egressPolicy` (switch, pod, Service and node ranges, blocked addresses, DNS and ingress namespaces and ports, notification targets), set per environment through `scorpio.egressPolicy`. Verified by the same file: defaults, own ranges, node ranges with the ingress ports only, further targets, an incomplete target fails, an empty range fails, switched off, and what helm says after the installation.
- [x] 1.3 Every environment renders the policy. Verified by 1.1's file, which renders all five environments with helmfile, as `test/bats-unit/helm-environments.bats` does.

## 2. The contract

- [x] 2.1 The broker contract test covers *A failed notification shows in its subscription*: a refused connection, `timesFailed`, `lastFailure`, `failed`, the other subscription notified of three changes within seconds, liveness up. Verified by `test/context-broker/run.sh` against the pinned broker.

## 3. End to end, in the broker shard

- [x] 3.1 `test/bats/test-scorpio/test-scorpio-egress.bats`: one entity change, two subscriptions, each through a Service. The target with the labels of XANA's backend receives it; another pod receives nothing, though it answers a pod that isn't the broker; the blocked subscription shows the failure. Verified by the broker shard.
- [x] 3.2 The same suite proves that the policy is the reason: with the policy removed the other pod receives the notification; the policy is back after the test, also after a failure. Verified by the broker shard.
- [x] 3.3 The same suite covers the metadata address: something answers there for the test; a test pod under a copy of the policy gets no connection, a pod without it does. Verified by the broker shard.
- [x] 3.4 MQTT delivery with the policy on: `test-scorpio-mqtt-subscriptions.bats` runs unchanged. Verified by the broker shard.

## 4. Documentation

- [x] 4.1 `helm/charts/scorpio/README.md`, section "Egress": what is reachable and why, the values, reading the cluster's ranges, the check, clusters that don't enforce or that drop, what an operator sees for a blocked subscription. Verified by the review against `helm/context-broker-egress`.
- [x] 4.2 `helm/README.md`: the upgrade note with the command that lists subscriptions and their endpoints; comments in `environment/production.yaml` and `environment/oep.yaml` name the ranges to set. Verified by the review, and the environments still render.

## 5. Follow-ups

- [x] 5.1 A follow-up in the broker's fork: #1483.
