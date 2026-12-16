## MODIFIED Requirements

### Requirement: A failed notification shows in its subscription
A notification whose connection is refused, or that reaches a time limit, SHALL count as failed in its subscription, with `timesFailed`, `lastFailure` and the status `failed` (CIM 009 clause 5.2.14). It SHALL NOT noticeably delay the notifications of other subscriptions, nor change the broker's health. Relied on by: the operators of the platform.

#### Scenario: The subscription after a refused connection
- **WHEN** the connection to a subscription's endpoint is refused
- **THEN** a read of the subscription shows `timesFailed` above zero, a `lastFailure` and the status `failed`

#### Scenario: Other subscriptions and the broker's health
- **WHEN** the connection of one subscription is refused for three changes in a row, and another subscription for the same type has a reachable endpoint
- **THEN** the other endpoint is notified of each change within seconds, and the broker's liveness check stays up

#### Scenario: Time limits of notification connections
- **WHEN** the endpoint of one subscription doesn't answer, and entities of its type change once a second while another subscription for the type has a reachable endpoint
- **THEN** the other endpoint is notified of each change within seconds, and the first subscription shows its notifications as failed

## ADDED Requirements

### Requirement: Notifications have time limits
The broker SHALL limit how long it waits for a notification's connection, and for the whole notification with its retries and its answer. An endpoint that reached a limit SHALL get no new attempt until a pause has passed; one that answered its last notification SHALL pause only after two limits in a row. Limits and pauses SHALL be settings with defaults, over HTTP and MQTT. The standard leaves them open. Relied on by: the operators of the platform.

#### Scenario: One slow answer
- **WHEN** an endpoint that has answered before answers one notification too late
- **THEN** that notification counts as failed, and the next one is sent

#### Scenario: An endpoint that answers again
- **WHEN** the pause of an endpoint has passed and it answers the next notification
- **THEN** the following notifications are sent without a pause

#### Scenario: The settings
- **WHEN** an installation sets the limits in the chart's values
- **THEN** the broker runs with them
