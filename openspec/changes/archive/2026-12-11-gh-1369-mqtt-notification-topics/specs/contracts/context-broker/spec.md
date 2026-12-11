## ADDED Requirements

### Requirement: MQTT notification topics
A subscriber that signs in to the platform's MQTT broker with a token holding `Factory-Admin` or `Factory-Reader` on the `scorpio` client SHALL be able to subscribe and publish on `notifications/<realm>/<topic>`, where `<realm>` is the realm of its token and `<topic>` has one level or more. A subscription's MQTT endpoint with such a token SHALL deliver its notifications on such a topic. Wildcards SHALL be accepted below the realm. Relied on by: XanaAI live updates.

#### Scenario: A notification under the prefix of its realm
- **WHEN** a subscription's MQTT endpoint carries a factory token of realm `iff` and the topic `notifications/iff/<topic>`, and an entity of the subscribed type is created
- **THEN** the notification arrives on that topic for a subscriber signed in with a factory token of realm `iff`

#### Scenario: A wildcard below the realm
- **WHEN** a factory token of realm `iff` subscribes to `notifications/iff/#`
- **THEN** the subscription is accepted

### Requirement: Other MQTT topics refused to factory tokens
The broker SHALL refuse a factory token any topic outside the Sparkplug namespace (`spBv1.0/…`) and its realm's notification topics, including another realm's notification topics and a wildcard in place of the realm. During a transition, configured legacy prefixes (default `xana/explorer/`) SHALL be accepted for exact topics without wildcards only. The Sparkplug rules are unchanged. Relied on by: every realm's subscribers.

#### Scenario: An arbitrary topic
- **WHEN** a factory token publishes on or subscribes to a topic outside both Sparkplug and `notifications/`
- **THEN** the broker refuses it

#### Scenario: Another realm
- **WHEN** a factory token of realm `iff` publishes on `notifications/other/<topic>`, or subscribes to `notifications/+/<topic>` or `notifications/#`
- **THEN** the broker refuses it

#### Scenario: A legacy prefix
- **WHEN** a factory token publishes on `xana/explorer/<topic>` while that prefix is configured
- **THEN** the broker accepts it, but refuses a subscription to `xana/explorer/#`
