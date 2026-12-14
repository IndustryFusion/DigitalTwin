## ADDED Requirements

### Requirement: A deactivated SPARQL constraint or rule is not compiled
An `sh:sparql` constraint or an `sh:rule` rule that itself carries `sh:deactivated true` SHALL contribute no statement, with either method, while the other constraints and rules of its shape SHALL be compiled. A constraint or rule without `sh:deactivated`, or with `false`, SHALL be compiled as before.

#### Scenario: A deactivated constraint of an active shape
- **GIVEN** an active shape with two SPARQL constraints, of which one carries `sh:deactivated true` (as SemForge's Switch off writes it)
- **WHEN** a model that violates both is validated in SQLite and in the streaming job, with the classic and with the ladder method
- **THEN** the alert of the shape is the one of the active constraint, with its message and severity, as pySHACL reports it

#### Scenario: A deactivated rule of an active shape
- **WHEN** an `sh:rule` of an active shape carries `sh:deactivated true`
- **THEN** the rule constructs no attribute
