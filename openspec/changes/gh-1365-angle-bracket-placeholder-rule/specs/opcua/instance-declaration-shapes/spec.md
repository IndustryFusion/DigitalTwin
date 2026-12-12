## ADDED Requirements

### Requirement: A name in angle brackets makes an object member a placeholder whatever its modelling rule
An object member whose browse name is in angle brackets SHALL be a placeholder whatever its modelling rule. Its instances SHALL be found as the requirement "Membership of a placeholder is decided by name where the name can decide it" states, each an instance of the one attribute with its own `datasetId`. The rule SHALL only limit the count: `Optional` at most one, `Mandatory` exactly one, a placeholder rule any number. A re-declared placeholder SHALL keep its type's rule.

#### Scenario: Two children under an optional angle-bracket member stay two instances
- **GIVEN** a type with a member `<X>` of type `PartType` and the modelling rule `Optional`, and no declaration of `<X>` with a placeholder rule
- **WHEN** an instance of the type has the children `PartA` and `PartB`, both of `PartType`
- **THEN** the entity has the one attribute `has<X>` with two instances, whose `datasetId`s come from `PartA` and `PartB`, and validation reports more than one value for `has<X>`

#### Scenario: A mandatory angle-bracket member of a type without rules takes its instance
- **GIVEN** a type with a member `<Y>` of type `EmptyType` and the modelling rule `Mandatory`, where `EmptyType` has no rules of its own
- **WHEN** an instance of the type has one child `Box1` of `EmptyType`
- **THEN** the entity has the attribute `has<Y>` with one instance, whose `datasetId` comes from `Box1`, and `<Y>` conforms

#### Scenario: A re-declared placeholder stays the type's placeholder
- **GIVEN** a type whose member `Ports` is of a type with the placeholder `<Drive>` and the rule `OptionalPlaceholder`, and the declaration `Ports` re-declares `<Drive>` with the rule `Optional`
- **WHEN** an instance has a `Ports` child with a child `<Drive>`
- **THEN** that child is an instance of the placeholder `has<Drive>` of the `Ports` entity, with its own `datasetId`, and no member `<Drive>` with a limited count is added
