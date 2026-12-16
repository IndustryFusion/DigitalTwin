## MODIFIED Requirements

### Requirement: Subscriptions and notifications
A subscription to an entity type (CIM 009 clauses 5.8, 5.2.12) SHALL notify its MQTT or HTTP endpoint, when the platform allows it as a target (*Targets of notifications*), of every entity of that type created or changed, each under `data` with its `datasetId`, with or without `receiverInfo` or `notifierInfo` (clause 5.2.15). Without `notificationTrigger`, a delete SHALL NOT notify (clause 5.2.12). A subscription SHALL be readable by its id (clause 6.11.3.1). Relied on by: XanaAI live updates and alerts. Accepted deviation A4 of the baseline: see the scenarios.

#### Scenario: Create and merge
- **WHEN** a subscription exists for a type and entities of it are created, batch created, merged and appended to
- **THEN** every created or changed entity appears under `data` in a notification

#### Scenario: Batch merge of several entities
- **WHEN** a batch merge changes three entities of the type
- **THEN** each of the three appears in a notification with its new value; how many notifications carry them is left open

#### Scenario: Delete
- **WHEN** an entity of the type is deleted
- **THEN** no notification is sent for it

#### Scenario: A subscription read by its id
- **WHEN** a client with `Factory-Admin` reads a subscription it created by its id
- **THEN** the broker returns it

#### Scenario: MQTT endpoint without receiverInfo
- **WHEN** a subscription notifies an `mqtt://` endpoint without `receiverInfo`, as the first subscription of a freshly started broker
- **THEN** the notification arrives; without the fork's patch it is lost

## ADDED Requirements

### Requirement: Targets of notifications
A platform rule, not NGSI-LD: the broker SHALL deliver notifications to the platform's MQTT broker, to the configured targets inside the cluster, such as XanaAI's backend, and to endpoints outside the cluster. A notification to any other target inside the cluster SHALL never be delivered. Relied on by: the operators of the platform, XanaAI live updates and machine events. `helm/context-broker-egress` defines the allowed targets.

#### Scenario: A target that is not allowed
- **WHEN** a subscription names a target inside the cluster that the platform doesn't allow, and an entity of its type is created
- **THEN** the broker had accepted the subscription with `201`, and the target receives nothing, then or later

### Requirement: A failed notification shows in its subscription
A notification whose connection is refused SHALL count as failed in its subscription, with `timesFailed`, `lastFailure` and the status `failed` (CIM 009 clause 5.2.14). It SHALL NOT noticeably delay the notifications of other subscriptions, nor change the broker's health. Relied on by: the operators of the platform.

#### Scenario: The subscription after a refused connection
- **WHEN** the connection to a subscription's endpoint is refused
- **THEN** a read of the subscription shows `timesFailed` above zero, a `lastFailure` and the status `failed`

#### Scenario: Other subscriptions and the broker's health
- **WHEN** the connection of one subscription is refused for three changes in a row, and another subscription for the same type has a reachable endpoint
- **THEN** the other endpoint is notified of each change within seconds, and the broker's liveness check stays up
