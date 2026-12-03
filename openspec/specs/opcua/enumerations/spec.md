# opcua/enumerations Specification

## Purpose
Defines how enumeration variables of the instances generated from an OPC UA model get their values and default values, so that a correct model validates without violations and the same model always gives the same instances.

## Requirements

### Requirement: An enumeration variable without value gets a default that follows its value rank
When an instance's enumeration variable has no value, its generated value SHALL follow the variable's value rank: a value rank below 0, or none, SHALL give the enumeration's default member; a value rank of 0 or more SHALL give a list, empty unless array dimensions fix its length, in which case it SHALL hold that many default members.

#### Scenario: A mandatory enumeration array without value and dimensions conforms
- **GIVEN** a type with a mandatory variable `Rules` of an enumeration data type with value rank 1, and an instance whose `Rules` has neither a value nor array dimensions
- **WHEN** the instances and shapes are generated and validated
- **THEN** the instance's `hasRules` holds the empty list, and validation reports no violation for it

#### Scenario: A scalar enumeration without value keeps its default member
- **GIVEN** a type with a mandatory scalar variable `Rule` of an enumeration data type, and an instance whose `Rule` has no value
- **WHEN** the instances are generated
- **THEN** the instance's `hasRule` holds the enumeration's default member

### Requirement: Enumeration values are resolved within their enumeration
A member that belongs to several enumerations SHALL have a value node per enumeration in the knowledge, each naming its enumeration. Translating a variable's value into a member, and choosing an enumeration's default member, SHALL consider only the value nodes of the variable's enumeration.

#### Scenario: A member of two enumerations has one value node per enumeration
- **GIVEN** a member `OFF` with value 1 in `ModeAEnumeration` and value -1 in `ModeBEnumeration`
- **WHEN** the knowledge is generated
- **THEN** `OFF` is of both enumerations and has a value node for each, naming the enumeration and holding its value

#### Scenario: A value is translated into the member of its own enumeration
- **GIVEN** the enumerations above, where `OTHER` has value 0 in `ModeAEnumeration`, and an instance variable `ModeValue` of `ModeAEnumeration` with the value 0
- **WHEN** the instances are generated
- **THEN** `hasModeValue` holds `OTHER`

#### Scenario: The default member is the lowest value of the enumeration asked for
- **GIVEN** the enumerations above, and an instance variable `Mode` of `ModeAEnumeration` without value
- **WHEN** the instances are generated
- **THEN** `hasMode` holds `OTHER`, the member with the lowest value in `ModeAEnumeration`, not `OFF`, whose lowest value is in `ModeBEnumeration`

### Requirement: The default member of an enumeration is deterministic
When several members of an enumeration share its lowest value, the default member SHALL be the first of them by name, so that generating the same model twice gives the same instances.

#### Scenario: Two members with the same lowest value
- **GIVEN** an enumeration whose two members `A` and `B` both have its lowest value
- **WHEN** the default member is chosen, repeatedly
- **THEN** it is `A` every time

### Requirement: The binding of an enumeration variable has the form of the instance
The binding of an enumeration variable SHALL translate live values into a member, as a scalar, only when the variable's value rank is below 0 or not given; for a value rank of 0 or more it SHALL deliver the value as the list the instance holds.

#### Scenario: An enumeration variable with value rank 0
- **GIVEN** an enumeration variable with value rank 0
- **WHEN** its binding is generated
- **THEN** the binding has no scalar enumeration transform, and the instance holds a list
