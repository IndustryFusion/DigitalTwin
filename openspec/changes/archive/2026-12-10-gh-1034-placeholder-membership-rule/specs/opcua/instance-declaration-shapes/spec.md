## MODIFIED Requirements

### Requirement: Membership of a placeholder is decided by name where the name can decide it
A child SHALL count as an instance of a placeholder member, defined by a type or added by a declaration, when its whole browse name matches the placeholder's pattern or is the placeholder's own name. With a fixed part in the pattern, the name alone SHALL decide, and a wrong type is reported. If the whole browse name is the placeholder, the child SHALL be of the placeholder's type or a subtype. A fixed-name member SHALL take precedence; of several placeholders, the most specific type SHALL win.

#### Scenario: A named pattern does not take in other children
- **GIVEN** a declaration of `Link` that adds the placeholder `Item<no>` and the optional object `Inner`
- **WHEN** the referenced `Link` entity has the children `Item1` and `Inner`
- **THEN** only `Item1` is an instance of `Item<no>`, and `Inner` is not checked against `ItemType`

#### Scenario: A fully generic placeholder counts only children of its type
- **GIVEN** a declaration of `Mand` that adds the placeholder `<Part>` of type `ItemType`
- **WHEN** the referenced `Mand` entity has a child `Part1` of type `ItemType` and a child `Other` of another type
- **THEN** only `Part1` is an instance of `<Part>`, and no violation is reported for `Other`

#### Scenario: A named pattern of a type takes in a subtype and reports a wrong type
- **GIVEN** an `AlphaType` that defines the placeholder `Item<no>` of type `ItemType`, and a subtype `SubItemType` of `ItemType`
- **WHEN** an instance of `AlphaType` has the children `Item1` of type `ItemType`, `Item2` of type `SubItemType` and `Item3` of type `BaseObjectType`
- **THEN** all three are instances of `Item<no>`, and validation reports only that `Item3` is not of type `ItemType`

#### Scenario: A name that only contains the pattern is no instance
- **GIVEN** an `AlphaType` that defines the placeholder `Item<no>` of type `ItemType`
- **WHEN** an instance of `AlphaType` has a child `MyItem3` of type `ItemType`
- **THEN** `MyItem3` is not an instance of `Item<no>`

#### Scenario: A fully generic placeholder of a type takes in a subtype only
- **GIVEN** an `AlphaType` that defines the mandatory placeholder `<Part>` of type `PartType`, and a subtype `SubPartType` of `PartType`
- **WHEN** an instance of `AlphaType` has a child `PartB` of type `SubPartType` and a child `Other` of type `BaseObjectType`
- **THEN** `PartB` is an instance of `<Part>`, the mandatory `<Part>` is met, and no violation is reported for `Other`

#### Scenario: A child named as the placeholder is an instance
- **GIVEN** an `AlphaType` that defines the placeholder `<Part>` of type `PartType`
- **WHEN** an instance of `AlphaType` has a child of type `PartType` whose browse name is `<Part>`
- **THEN** that child is an instance of `<Part>`

#### Scenario: A fixed-name member takes precedence over a placeholder
- **GIVEN** an `AlphaType` that defines the placeholder `<Part>` and the optional object `Inner`, both of type `PartType`, which has no rules of its own
- **WHEN** an instance of `AlphaType` has a child `Inner` of type `PartType`
- **THEN** `Inner` is the member `Inner`, and not an instance of `<Part>`

#### Scenario: The placeholder of the most specific type is taken
- **GIVEN** an `AlphaType` that defines the placeholders `<Group>` of type `GroupType` and `<Part>` of type `PartType`, a subtype of `GroupType`
- **WHEN** an instance of `AlphaType` has a child `Sensor1` of type `PartType` and a child `Group1` of type `GroupType`
- **THEN** `Sensor1` is an instance of `<Part>` only, and `Group1` an instance of `<Group>`
