## Purpose
Defines the prepared rule sets of OPC UA companion specifications: hand-written KMS packages of SPARQL rules that implement what a specification states in prose, where they live, how a rule is written and tested, how rule sets are named, versioned and catalogued, and the rules of the core rule set.

## ADDED Requirements

### Requirement: A rule set is a KMS package per companion specification
A rule set SHALL be a format-1 KMS package in `semantic-model/opcua/rulesets/<abbreviation>/`, where the abbreviation names the companion specification (`core` for the OPC UA core specification). It SHALL be named `uarules-<abbreviation>` and SHALL be committed, not generated.

#### Scenario: The core rule set
- **WHEN** `semantic-model/opcua/rulesets/core/` is verified with `semforge verify`
- **THEN** it passes, and its descriptor names `uarules-core`

### Requirement: The roles of a rule set
A rule set's shacl role SHALL be a directory with one document per rule. Its knowledge role SHALL hold an ontology for the rule set and only those terms of the specification that its rules and examples name, each stated as the specification's generated ontology states it. Its model-instance role SHALL hold no entity.

#### Scenario: Nothing new about the specification's terms
- **GIVEN** the generated package of the pump example, whose knowledge holds the core ontology
- **WHEN** the knowledge of `uarules-core` is compared with it
- **THEN** every triple about a term of the core namespace that `uarules-core` states is also in the generated package's knowledge

#### Scenario: No entities
- **WHEN** the model-instance role of `uarules-core` is read
- **THEN** it holds no entity

### Requirement: A rule is a node shape with one SPARQL constraint
Each document of a rule set's shacl role SHALL hold one rule: one node shape with exactly one `sh:sparql` constraint, an `sh:message`, an `sh:severity`, and a `dcterms:source` naming the clause of the specification the rule implements. A rule set SHALL hold no SPARQL in files of its own outside the shapes.

#### Scenario: The EURange rule
- **WHEN** `rulesets/core/shacl/eurange.ttl` is read
- **THEN** it holds one node shape with one `sh:sparql`, a message, the severity warning, and the source `OPC 10000-8, 5.3.2`

#### Scenario: A second constraint in one shape
- **WHEN** a rule's shape holds two `sh:sparql` constraints
- **THEN** the rule set's check fails, naming the shape

### Requirement: Every rule has a good and a bad example
For every rule, the rule set's examples suite SHALL hold at least one example that expects no violation of the rule and one that expects the rule to fire and asserts it. The rule set's tests SHALL pass, and its coverage SHALL be 100 %.

#### Scenario: Tests of the core rule set
- **WHEN** `semforge verify --tests` is run on `rulesets/core/`
- **THEN** every example meets its expectations, and the coverage is 100 %

### Requirement: Rule sets are checked in CI
The Build workflow SHALL verify and test every rule set in `semantic-model/opcua/rulesets/`, pack it, and check that each rule follows the form of a rule. A rule set that fails SHALL fail the Build, naming the rule set.

#### Scenario: A rule without an example
- **WHEN** a rule is added to `uarules-core` without an example that asserts it
- **THEN** the Build fails, naming `uarules-core` and the coverage

### Requirement: A rule set is versioned by what its rules decide
A rule set SHALL have its own semantic version. A change that makes any rule judge any data otherwise SHALL raise the MAJOR version; adding a rule SHALL raise at least the MINOR version; a change of messages, sources or documentation only SHALL raise at least the PATCH version. A MINOR version can therefore raise alerts that the version before did not.

#### Scenario: A rule added
- **WHEN** a second rule is added to `uarules-core` 1.0.0
- **THEN** the next version is 1.1.0 or higher, and a package updated to it may raise alerts of the new rule

#### Scenario: A bound made exclusive
- **WHEN** a rule of `uarules-core` 1.1.0 is changed so that a value on a bound violates it
- **THEN** the next version is 2.0.0

### Requirement: The catalogue names the rule set of each specification
`semantic-model/opcua/rulesets/catalog.yaml` SHALL map the namespace URI of each companion specification that has a rule set to the rule set's directory, its version, and the versions of the specification it supports, given as `MAJOR.MINOR` of the specification's model version. The version in the catalogue SHALL be the version the rule set's descriptor declares; a difference SHALL fail the rule sets' check, naming the rule set.

#### Scenario: The core entry
- **WHEN** the catalogue is read
- **THEN** it maps `http://opcfoundation.org/UA/` to `core`, the version of `uarules-core`, and the supported version `1.05`

#### Scenario: Catalogue behind the rule set
- **WHEN** `uarules-core` declares 1.1.0 and the catalogue still says 1.0.0
- **THEN** the check fails, naming `uarules-core` and both versions

### Requirement: The value of an attribute lies within its EURange
The core rule set SHALL hold the rule `EURange`, targeting every OPC UA object (`opcua:BaseObjectType` and its subclasses). It SHALL fire for an entity when one of its attributes has a numeric value and a sub-attribute `opcua:hasEURange` whose JSON holds `xsd:Body` / `xsd:Range` with `xsd:Low` and `xsd:High`, and the value is below `xsd:Low` or above `xsd:High`. Both bounds SHALL be included in the range. Its severity SHALL be warning.

#### Scenario: Inside, on a bound, outside
- **GIVEN** an entity whose attribute `hasMotorTemperature` has an `EURange` with `xsd:Low` 0.0 and `xsd:High` 400.0
- **WHEN** its value is 25.0, 400.0, or 401.0
- **THEN** the rule does not fire for 25.0 and 400.0, and fires for 401.0 with the severity warning

#### Scenario: Back in range
- **GIVEN** the rule fired for an entity whose value is 401.0
- **WHEN** the value becomes 300.0
- **THEN** the entity's alert of the rule is cleared, in the streaming job and in the SQLite batch run

### Requirement: What the EURange rule does not judge
A missing bound SHALL leave that side of the range open. The rule `EURange` SHALL NOT judge an attribute whose range is empty, whose `xsd:Low` is greater than its `xsd:High`, whose value is no number, or whose range JSON holds no number at a bound. No unit conversion SHALL take place.

#### Scenario: One bound missing
- **GIVEN** an `EURange` with `xsd:High` 400.0 and no `xsd:Low`
- **WHEN** the value is -1000.0, or 401.0
- **THEN** the rule does not fire for -1000.0, and fires for 401.0

#### Scenario: Nothing to judge
- **WHEN** the `EURange` is empty, or has `xsd:Low` 10.0 and `xsd:High` 5.0, or the value is the text `"high"`
- **THEN** the rule does not fire

### Requirement: The EURange alert names the attributes and their ranges
The rule `EURange` SHALL raise one alert per entity. Its text SHALL name every attribute of the entity that violates it, by the attribute's IRI, with its range written as `<attribute> not in [<low>, <high>]` and an open side written as `-INF` or `INF`, sorted and joined with `; `. The text SHALL NOT contain the attribute's value, so that it changes only when the set of violating attributes or their ranges change.

#### Scenario: Two attributes out of range
- **GIVEN** an entity whose `hasMotorTemperature` (range 0.0 to 400.0) and `hasPressure` (range 0.0 to 8.0) are both out of range
- **WHEN** the rule is evaluated
- **THEN** the entity has one alert of the rule, whose text names both attributes with their ranges, sorted, and neither value

#### Scenario: A new value still out of range
- **GIVEN** the entity's alert above
- **WHEN** `hasMotorTemperature` changes from 401.0 to 450.0
- **THEN** the alert's text does not change

### Requirement: An instance carries the EURange of its declaration
An instance variable with its own non-empty `EURange` SHALL carry that range. An instance variable without one, or with an empty one, SHALL carry the `EURange` of the nearest declaration of the variable in its type's hierarchy, when that declaration has a non-empty one.

#### Scenario: Own range
- **WHEN** a type declares a variable with the range 0.0 to 400.0, and the instance's variable has the range 0.0 to 300.0
- **THEN** the instance's attribute carries 0.0 to 300.0

#### Scenario: Range of the declaration
- **WHEN** a type declares a variable with the range 0.0 to 400.0, and the instance's variable has no `EURange`
- **THEN** the instance's attribute carries 0.0 to 400.0
