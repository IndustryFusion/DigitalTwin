## ADDED Requirements

### Requirement: An update names the rules it adds and removes
The report of `semforge component update` SHALL name each node shape with a SPARQL constraint that the new version declares and the old one does not, as an added rule, and each that the old version declares and the new one does not, as a removed rule. When a rule is added, the report SHALL say that the update may raise alerts of the added rules. Added and removed rules alone SHALL NOT refuse the update.

#### Scenario: A generated package with a new rule
- **WHEN** a component `opcua-pumps` 0.1.0, which holds `uarules-core` 1.0.0, is updated to `opcua-pumps` 0.2.0, which holds `uarules-core` 1.1.0 with the added rule shape `InstrumentRange`
- **THEN** the component is replaced, and the report names `InstrumentRange` as an added rule and says that it may raise new alerts

#### Scenario: A rule removed
- **WHEN** the new version no longer declares a rule shape of the old one
- **THEN** the report names that shape as a removed rule

### Requirement: An update keeps the major versions of what a component was assembled from
When a component was assembled from other packages (`assembledFrom`), `semforge component update` SHALL refuse a new version of the same major line in which one of those packages has another MAJOR version or is missing, naming it, and SHALL say that such a change needs a new major version of the component. `semforge component switch` SHALL take it.

#### Scenario: A rule set's major version inside a minor update
- **WHEN** the component `opcua-pumps` 0.1.0, assembled from `uarules-core` 1.1.0, is updated to `opcua-pumps` 0.2.0, assembled from `uarules-core` 2.0.0
- **THEN** nothing is replaced, and the report names `uarules-core` 2.0.0 and says that a new major version of `opcua-pumps` is needed

#### Scenario: A rule set's minor version
- **WHEN** the same component is updated to `opcua-pumps` 0.2.0, assembled from `uarules-core` 1.2.0
- **THEN** the component is replaced
