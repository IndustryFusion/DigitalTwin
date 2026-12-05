## MODIFIED Requirements

### Requirement: Validation stops after one relationship
Members added by a declaration that is reached through more than one relationship from the owning type SHALL NOT be validated. Variables and their properties SHALL NOT count as a relationship.

#### Scenario: An addition two relationships deep is not validated
- **GIVEN** an `OwnerType` whose child `Link` has a child object `Inner`, and the declaration of `Inner` adds a variable `Level`
- **WHEN** the shapes are generated
- **THEN** no shape constrains `hasLevel` of the `Inner` entity

#### Scenario: A property of an added variable does not count as a relationship
- **GIVEN** a declaration of `Link` that adds a variable `Level` with a property `EURange` defined by Level's variable type
- **WHEN** the shapes are generated
- **THEN** the node shape for `Link` constrains `hasLevel` and its `hasEURange` as for a variable defined by a type

#### Scenario: The unit of an added variable
- **GIVEN** a declaration of `Link` that adds a variable `Level` whose `EngineeringUnits` are a UN/CEFACT unit
- **WHEN** the shapes are generated
- **THEN** the node shape for `Link` requires that unit as the `unitCode` of `hasLevel`, as for a variable defined by a type
