## ADDED Requirements

### Requirement: Subscriber manages subscriptions
A platform role rule, not NGSI-LD, for the subscription operations of CIM 009 clauses 5.8, 6.10 and 6.11: a token with the `scorpio` roles `Factory-Reader` and `Subscriber` SHALL be allowed to create, update and delete subscriptions, and SHALL be refused every entity write with `403`. A token with only `Factory-Reader` SHALL be refused a subscription create with `403`. Relied on by: XanaAI live updates and machine events (service account of `xana`).

#### Scenario: Subscriber creates and deletes a subscription
- **WHEN** a client with `Factory-Reader` and `Subscriber` creates a subscription to an entity type and then deletes it
- **THEN** the broker answers `201` to the create and `204` to the delete

#### Scenario: Subscriber writes no entity
- **WHEN** a client with `Factory-Reader` and `Subscriber` creates an entity
- **THEN** the broker refuses it with `403`

#### Scenario: Reader may not subscribe
- **WHEN** a client with only `Factory-Reader` creates a subscription
- **THEN** the broker refuses it with `403`

## MODIFIED Requirements

### Requirement: What the platform doesn't rely on
The platform SHALL NOT depend on the broker's temporal API, tenants, `Link` context headers on writes, context source registrations, its `@context` endpoint, its own Kafka topics, or the roles `Factory-Writer` and `Factory-Editor`. A broker update MAY change these.

#### Scenario: Searching the platform
- **WHEN** a change makes a component use one of these
- **THEN** it adds a requirement to this specification in the same change
