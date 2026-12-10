## MODIFIED Requirements

### Requirement: Placeholder instances may be in any namespace
A child SHALL count as an instance of a placeholder member whatever the namespace of its browse name. Otherwise its membership SHALL be decided as `opcua/instance-declaration-shapes` states in the requirement "Membership of a placeholder is decided by name where the name can decide it".

#### Scenario: A placeholder instance of namespace 0
- **GIVEN** an `AlphaType` that declares the optional placeholder `1:<Part>` of type `PartType`
- **WHEN** an instance has the child `0:PartA` of type `PartType`
- **THEN** `PartA` is an instance of `<Part>`, and no violation is reported for it
