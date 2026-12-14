# opcua/instance-declaration-shapes Specification

## Purpose
Defines how the SHACL shapes generated from an OPC UA information model validate the members that a child's instance declaration adds beyond what the child's own type defines, so that everything a type defines is validated.

## Requirements

### Requirement: Additions of a child declaration are validated through the relationship
When an object child declaration of a type declares members that its own type, including the type's supertypes, does not define, the generated shapes SHALL constrain the entity referenced by that child's relationship with a node shape for the declaration. The node shape SHALL have no target of its own and SHALL be applied through the relationship's object.

#### Scenario: A mandatory added variable is required on the referenced entity
- **GIVEN** an `OwnerType` with a mandatory child `Link` declared as `BaseObjectType`, whose declaration adds a mandatory variable `Level` of data type Double
- **WHEN** the shapes are generated and an `OwnerType` entity's `hasLink` relationship refers to an entity without `hasLevel`
- **THEN** validation reports a violation on the `OwnerType` entity for its `hasLink` attribute

#### Scenario: The referenced entity satisfies the declaration
- **GIVEN** the same model
- **WHEN** the entity referenced by `hasLink` has `hasLevel` with a Double value
- **THEN** validation reports no violation for `hasLink`

### Requirement: The node shape follows the declaration's members
The node shape SHALL constrain each added member as a member of the same kind defined by a type is constrained: a mandatory member SHALL be required, an optional member SHALL NOT be required, and an added variable SHALL be constrained by its data type and value rank.

#### Scenario: An optional added member may be absent
- **GIVEN** a declaration that adds an optional variable `Note`
- **WHEN** the referenced entity has no `hasNote`
- **THEN** validation reports no violation for it

#### Scenario: An added variable with the wrong data type is reported
- **GIVEN** a declaration that adds a variable `Level` of data type Double
- **WHEN** the referenced entity's `hasLevel` holds a string
- **THEN** validation reports a violation on the owning entity for its relationship

### Requirement: Placeholder members added by a declaration are constrained per instance
A placeholder member that a declaration adds SHALL be constrained in the node shape as a placeholder defined by a type is constrained: each instance, identified by its `datasetId`, SHALL be checked on its own, and the count SHALL be the number of distinct `datasetId`s. A mandatory placeholder SHALL require at least one instance.

#### Scenario: One of several instances refers to an entity of the wrong class
- **GIVEN** a declaration of `Link` that adds an optional placeholder `Item<no>` of type `ItemType`
- **WHEN** the referenced `Link` entity has children `Item1` and `Item2`, and only `Item2` is not an `ItemType`
- **THEN** validation reports a violation on the owning entity for its relationship to `Link`, and the `Item1` instance alone would conform

#### Scenario: A mandatory placeholder without instances is reported
- **GIVEN** a declaration of `Mand` that adds a mandatory placeholder `<Part>`
- **WHEN** the referenced `Mand` entity has no instance of it
- **THEN** validation reports a violation on the owning entity for its relationship to `Mand`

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

### Requirement: Placeholder membership is documented
The documentation of the OPC UA tools SHALL describe the shapes generated for members that an instance declaration adds, the one-relationship limit and its report, and how placeholder membership is decided, including that for a fully generic placeholder a child of a wrong type cannot be told apart from an unrelated child.

#### Scenario: A reader learns why a wrong-typed child of a generic placeholder is not reported
- **WHEN** a reader looks up placeholders in the documentation of the OPC UA tools
- **THEN** it explains the name-based and the type-based membership, gives an example of each, and states the limitation of fully generic placeholders

### Requirement: The constraints of the child's type still apply
The node shape SHALL be in addition to the constraints of the child's declared type: the referenced entity SHALL also be validated against its type, and the relationship SHALL still require the referenced entity to be of the declared type.

#### Scenario: A violation of the child's own type is reported as before
- **GIVEN** a child declared with a type that requires a variable `Status`, and a declaration that adds a variable `Level`
- **WHEN** the referenced entity has `hasLevel` but no `hasStatus`
- **THEN** validation reports the missing `hasStatus` on the referenced entity, as it does without the addition

### Requirement: Declarations without additions are generated as before
For a child declaration that adds no member beyond its type, the generated shapes SHALL be the same as without this capability.

#### Scenario: No addition, no node shape
- **GIVEN** a child declaration whose members are all defined by its type
- **WHEN** the shapes are generated
- **THEN** no node shape is generated for it, and the owning type's shape is unchanged

### Requirement: Entity types are unchanged
The generated instances SHALL keep the declared type of every child entity; no type SHALL be generated or assigned for a declaration.

#### Scenario: The referenced entity keeps its declared type
- **GIVEN** a child `Link` declared as `BaseObjectType` with an added variable
- **WHEN** the instances are generated
- **THEN** the `Link` entity's type is `BaseObjectType`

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

### Requirement: Additions that are not validated are reported once per owning type
The generator SHALL report every owning type that has additions beyond one relationship, once per type, with the number of such declarations and their browse paths. It SHALL NOT report them once per declaration.

#### Scenario: Several deep additions in one type give one report
- **GIVEN** an `OwnerType` with three declarations that add members two relationships deep
- **WHEN** the shapes are generated
- **THEN** the generator's output contains one report for `OwnerType` naming the three browse paths, and no further report for them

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
