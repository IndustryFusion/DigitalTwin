# Design

## Context

The broker's pod opens connections for its own work (Postgres, Kafka,
Keycloak, name resolution) and on behalf of its clients: to the endpoints of
subscriptions over HTTP and MQTT, to remote `@context` documents, and to
registered context sources, which the platform doesn't use. One pod runs all
of the broker (`aaio`), so one policy covers them.

The chart of Fuseki already has a NetworkPolicy for incoming connections
(#1370), with values for the ingress controller's namespaces and for XANA.

## Decisions

### A NetworkPolicy now, the allowlist in the broker later

The policy needs no change in the broker, covers every kind of outgoing
connection, and holds even when the broker has a flaw. It can't tell a client
why nothing arrives. The alternative, an allowlist in the broker, answers
`400`, but needs a patch of the fork and has to handle host names that resolve
to other addresses later. It follows with #1433. Both together are the goal.

### Allow what is needed, and everything outside the cluster

| Reachable | Why | How it is named |
|---|---|---|
| Name resolution | every host name | the DNS namespaces, port 53 |
| Postgres | the broker's data | the database cluster's pods, 5432 |
| Kafka | the broker's own messages | the Kafka cluster's pods, 9092 and 9093 |
| The MQTT broker | `mqtt://` and `mqtts://` notifications | EMQX's pods, 1883 and 8883 |
| Keycloak, by its Service | signing keys | Keycloak's pods, 8080 and 8443 |
| The ingress controller | the broker uses Keycloak's external URL, which leads back into the cluster | its namespaces, on the ingress ports |
| Notification targets inside the cluster | XANA's backend by default | a list of namespace, pod selector and ports |
| Every address outside the cluster | customers' endpoints, remote contexts | all addresses except the ranges below |

Pods are named by selectors, not by Service addresses: a policy sees a
connection after the Service address became the pod's address.

The alternative, only listed addresses outside the cluster too, was rejected
for 1.0: endpoints and contexts on the internet are part of normal use, and a
policy knows addresses only, not host names.

### The cluster's ranges are values, with k3s's as defaults

Kubernetes has no way to say "inside the cluster" in a policy. So the open
rule excludes the pod range, the Service range, the metadata address and
whatever an installation adds. The defaults are those of k3s (`10.42.0.0/16`,
`10.43.0.0/16`), in every environment, as decided on the issue. The documentation says that
every other cluster must set its own, and how to read them.
An empty range fails the rendering.

A wrong range can't be detected by the chart. It either leaves the cluster
open to the broker or blocks an endpoint outside. The documentation therefore
includes a check an operator runs after the installation.

### The nodes' addresses

The nodes aren't in the pod or Service range, and some services listen on
them. No default fits, so `nodeCidrs` is empty by default. When it is set, the
broker reaches the nodes only on the ingress ports, as Keycloak's external URL
may lead to a node. Production must set it, and helm says so after an
installation while it is empty.

Alternative: exclude all private ranges. Rejected: plants run their endpoints
in private networks, and those notifications would stop.

### What a client and an operator see

A subscription for a target that isn't allowed is created with `201`, as the
broker doesn't know the policy. Each notification fails, and the broker
records it in the subscription as CIM 009 clause 5.2.14 defines:
`timesFailed`, `lastFailure` and `status: failed`. It also logs
`failed to send notification for subscription` with the subscription's id.
Over HTTP it tries four times in a row per notification, and it doesn't send
the notification again later.

Measured with the platform's broker, a subscription for a blocked target and
one for an allowed target on the same entities, when the network refuses the
blocked connection: the allowed target was notified within 0.1 s of each
change, the blocked one counted one failure per change, and liveness stayed
up.

### Plugins that refuse and plugins that drop

A network plugin either refuses a blocked connection, as k3s's does, or drops
it silently. It should refuse, because a dropped connection takes longer to
fail. The documentation says so, and the contract's statements on failed
notifications are for refused connections.

Alternative: ship the policy switched off where the plugin may drop. Rejected:
the chart can't know the plugin, and the protection is worth more.

### IPv6

The open rule is for IPv4. The rules that name pods hold for both address
families, so on a cluster with both the broker reaches no IPv6 address outside
the cluster. Opening all of IPv6 would need the cluster's IPv6 ranges as
further values; without them it would open the cluster's own pods.

### On by default, with a switch

The policy is on in every environment. `enabled: false` removes it, for an
installation that can't list its targets in time. A cluster that doesn't
enforce NetworkPolicies accepts the object and ignores it, so the
documentation says that there is no protection then.

## Relation to existing specs

- "Subscriptions and notifications" promises every notification to every
  endpoint. The delta limits that to targets the platform allows.
- "Remote contexts" stays true for contexts outside the cluster and those
  behind the ingress.
- "What the platform doesn't rely on" names context source registrations, so
  blocking sources inside the cluster takes nothing from the platform.

## Risks

- **A service of the installation inside the cluster stops being notified.**
  It has to be listed first; the upgrade notes in `helm/README.md` say so and
  show how to find such subscriptions.
- **The platform's own path is missing from the list.** The end-to-end shards
  run the platform with the policy on: entities, MQTT notifications, sign-in
  and Kafka.
- **A new pod's first connections** may be refused for about a second until
  the policy knows the pod. The broker retries its start-up connections.
