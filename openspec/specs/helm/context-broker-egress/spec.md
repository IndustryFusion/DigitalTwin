# helm/context-broker-egress Specification

## Purpose
Defines where the context broker's pod may connect to: which services of the platform and which other targets stay reachable, which values of an installation decide it, and what the protection depends on. The broker connects to endpoints its clients name, so the platform, not the client, decides what is reachable from inside the cluster.

## Requirements

### Requirement: The broker reaches only allowed targets inside the cluster
Inside the cluster, the context broker's pod SHALL reach only name resolution, its database, Kafka, the MQTT broker, Keycloak, the ingress controller and the configured notification targets, each on the ports it needs. It SHALL NOT reach any other pod, neither by the pod's address nor through a Service. This holds for every connection the broker opens: a notification, a remote `@context` or its own work.

#### Scenario: Another pod of the cluster
- **WHEN** a subscription names a pod that is no allowed target, by a Service in front of it, and an entity of the subscribed type is created
- **THEN** the pod receives nothing, while an allowed target with a subscription for the same entity is notified

#### Scenario: Without the policy
- **WHEN** the policy is removed and the same subscription is triggered again
- **THEN** the pod receives the notification, which shows that the policy kept it away

#### Scenario: The platform keeps working
- **WHEN** the platform runs with the policy
- **THEN** entities are written and read with a token of Keycloak, entity changes reach the Debezium bridge, and a subscription with an endpoint at the platform's MQTT broker is notified

### Requirement: Targets outside the cluster stay reachable
The broker SHALL reach every IPv4 address outside the cluster, except the cloud metadata address and the addresses an installation blocks.

#### Scenario: A target outside the cluster
- **WHEN** the policy is rendered for any environment
- **THEN** it allows every IPv4 address except the cluster's ranges, the metadata address and the configured blocked addresses

#### Scenario: The metadata address
- **WHEN** a pod under the same rules as the broker connects to the metadata address, while something answers there
- **THEN** it gets no connection, and a pod without those rules does

### Requirement: Notification targets inside the cluster are values
An installation SHALL name further HTTP targets inside the cluster by namespace, pod selector and ports, without changing the chart. XANA's backend SHALL be such a target by default.

#### Scenario: XANA's backend
- **WHEN** a subscription names a pod that carries the labels of XANA's backend in XANA's namespace, on the backend's port
- **THEN** it is notified

#### Scenario: A target of the installation
- **WHEN** an installation adds a namespace, a pod selector and a port to the targets
- **THEN** the rendered policy allows the broker those pods on that port, and XANA's backend only if the list still names it

### Requirement: The cluster's ranges belong to the environment
The pod range, the Service range, the nodes' ranges and further blocked addresses SHALL be values every environment can set. Without a value the pod and Service ranges SHALL be those of k3s. Rendering SHALL fail when the pod or the Service range is empty. When the nodes' ranges are set, the broker SHALL reach the nodes only on the ingress ports.

#### Scenario: Every environment renders the policy
- **WHEN** the platform is rendered for `default`, `production`, `oep`, `highthroughput` and `highthroughput-ci`
- **THEN** each contains the policy for the broker's pod, with the ranges of that environment or the defaults

#### Scenario: An environment with its own ranges
- **WHEN** an environment sets its pod, Service and node ranges
- **THEN** the rendered policy excludes exactly those ranges, and allows the node ranges on the ingress ports

#### Scenario: The nodes' ranges are empty
- **WHEN** the platform is installed with the policy on and without the nodes' ranges
- **THEN** the installation says that the policy doesn't cover the nodes and that production must set them

#### Scenario: A range is missing
- **WHEN** the pod or the Service range is empty
- **THEN** the rendering fails and names the value

### Requirement: The policy can be switched off
The policy SHALL be on in every environment by default, and an installation SHALL be able to switch it off with one value.

#### Scenario: Switched off
- **WHEN** an installation switches the policy off
- **THEN** the platform renders without it, and everything else is unchanged

### Requirement: The documentation states what the broker reaches
The chart's documentation SHALL say what the broker reaches and why, that production must set its cluster's ranges, and how to read them. The upgrade notes SHALL tell an installation to list its notification targets inside the cluster before it upgrades, and how to find the subscriptions concerned.

#### Scenario: Before an upgrade
- **WHEN** an operator with a subscription for a service of the installation inside the cluster follows the upgrade notes
- **THEN** the notes lead to that subscription and to the value that keeps it working

### Requirement: The documentation states what the protection depends on
The documentation SHALL say that a cluster whose network plugin doesn't enforce NetworkPolicies gets no protection although the policy is installed, and give a check for it. It SHALL say that a plugin should refuse blocked connections rather than drop them.

#### Scenario: An operator checks the protection
- **WHEN** an operator follows the documented check after the installation
- **THEN** it shows whether the cluster enforces the policy for the broker

#### Scenario: A cluster that ignores NetworkPolicies
- **WHEN** the platform is installed on such a cluster
- **THEN** the installation succeeds, and the documented check shows that the broker isn't restricted
