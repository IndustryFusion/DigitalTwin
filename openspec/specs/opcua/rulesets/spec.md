# opcua/rulesets Specification

## Purpose
Defines the prepared rule sets of OPC UA companion specifications: hand-written KMS packages of SPARQL rules that implement what a specification states in prose, where they live, how a rule is written, identified and tested, how rule sets are named, versioned and catalogued, and the rules of the core rule set.

## Requirements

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
Each document of a rule set's shacl role SHALL hold one rule: one node shape with exactly one `sh:sparql` constraint and a `dcterms:source` naming the clause of the specification the rule implements. The `sh:message` and the `sh:severity` SHALL be on the `sh:sparql` constraint, and the shape SHALL carry the same `sh:severity`. A rule set SHALL hold no SPARQL in files of its own outside the shapes.

#### Scenario: The EURange rule
- **WHEN** `rulesets/core/shacl/eurange.ttl` is read
- **THEN** it holds one node shape with one `sh:sparql` carrying a message and the severity warning, the shape carries the severity warning, and its source is `OPC 10000-8, 5.3.2`

#### Scenario: A second constraint in one shape
- **WHEN** a rule's shape holds two `sh:sparql` constraints
- **THEN** the rule-set check fails, naming the shape

#### Scenario: Severity in one place only
- **WHEN** a rule's `sh:sparql` carries a severity and its shape carries none, or another one
- **THEN** the rule-set check fails, naming the shape

### Requirement: A rule is identified by the IRI of its shape
The shape of a rule SHALL have an IRI in the namespace of its rule set, `https://industry-fusion.com/rulesets/<abbreviation>/`, and SHALL keep it across versions. A rule whose shape is renamed SHALL count as one rule removed and one rule added.

#### Scenario: The EURange rule's IRI
- **WHEN** the shape of the rule `EURange` is read
- **THEN** its IRI is `https://industry-fusion.com/rulesets/core/EURange`

#### Scenario: A blank node
- **WHEN** a rule's shape is a blank node, or has an IRI outside the rule set's namespace
- **THEN** the rule-set check fails, naming the document

### Requirement: Every rule fires and holds in an example
For every rule, the rule set's examples suite SHALL hold at least one example that asserts the rule fires and one in which the rule does not fire. The rule set's descriptor SHALL declare a coverage threshold of 100 %. The rule-set check SHALL fail for a rule without either kind of example. Examples SHALL name their attributes in a namespace of the rule set's own, not in that of another specification.

#### Scenario: Tests of the core rule set
- **WHEN** the rule-set check runs on `rulesets/core/`
- **THEN** every example meets its expectations, every rule has a firing and a conforming example, and the coverage is 100 %

#### Scenario: A rule without a conforming example
- **WHEN** a rule has an example that asserts it fires, and no example in which it does not fire
- **THEN** the rule-set check fails, naming the rule

### Requirement: Rule sets are checked in CI
The Build workflow SHALL run the rule-set check on every rule set in `semantic-model/opcua/rulesets/` and pack it. A rule set that fails SHALL fail the Build, naming the rule set.

#### Scenario: A rule without an example
- **WHEN** a rule is added to `uarules-core` without an example that asserts it
- **THEN** the Build fails, naming `uarules-core` and the rule

### Requirement: A rule set is versioned by what its rules decide
A rule set SHALL have its own semantic version. A change of a rule's query, target or severity SHALL raise the MAJOR version, as it can make the rule judge data otherwise; adding a rule SHALL raise at least the MINOR version; removing a rule SHALL raise the MAJOR version; a change of messages, sources or documentation only SHALL raise at least the PATCH version. A MINOR version can therefore raise alerts that the version before did not.

#### Scenario: A message changed
- **WHEN** only the message of `EURange` changes, and the version is raised from 1.1.0 to 1.1.1
- **THEN** the rule-set check passes

### Requirement: The version of a rule set is checked against the main branch
The rule-set check SHALL compare a rule set with its state on the main branch, and on the main branch itself with its state before the last change, and fail, naming the rule set and the rule, when its version is not raised as the versioning of rule sets requires. A query SHALL count as changed only when its parsed form differs, not for whitespace or the spelling of prefixes. A rule set that the main branch does not hold SHALL pass with any valid version.

#### Scenario: A new rule set
- **WHEN** the main branch holds no `uarules-core`, and the change adds it as 1.0.0
- **THEN** the rule-set check passes

#### Scenario: Unchanged
- **WHEN** `uarules-core` is the same as on the main branch, at the same version
- **THEN** the rule-set check passes

#### Scenario: A query reformatted
- **WHEN** only the whitespace and the prefixes of the query of `EURange` change, and the version is raised to the next PATCH
- **THEN** the rule-set check passes

#### Scenario: A rule added with a patch version
- **WHEN** a second rule is added to `uarules-core` 1.0.0, and its version becomes 1.0.1
- **THEN** the rule-set check fails, naming the added rule and saying that at least 1.1.0 is required

#### Scenario: A query changed with a minor version
- **WHEN** the query of the rule `EURange` of `uarules-core` 1.1.0 is changed, and its version becomes 1.2.0
- **THEN** the rule-set check fails, naming `EURange` and saying that 2.0.0 is required

### Requirement: The catalogue names the rule set of each specification
`semantic-model/opcua/rulesets/catalog.yaml` SHALL map the namespace URI of each companion specification that has a rule set to the rule set's directory, its version, and the versions of the specification it supports, given as `MAJOR.MINOR` of the specification's model version. The version in the catalogue SHALL be the version the rule set's descriptor declares; a difference SHALL fail the rule-set check, naming the rule set.

#### Scenario: The core entry
- **WHEN** the catalogue is read
- **THEN** it maps `http://opcfoundation.org/UA/` to `core`, the version of `uarules-core`, and the supported version `1.05`

#### Scenario: Catalogue behind the rule set
- **WHEN** `uarules-core` declares 1.1.0 and the catalogue still says 1.0.0
- **THEN** the check fails, naming `uarules-core` and both versions

### Requirement: The value of an attribute lies within its EURange
The core rule set SHALL hold the rule `EURange`, targeting the attributes that carry an `EURange` (`sh:targetSubjectsOf opcua:hasEURange`) at any depth. It SHALL fire for the entity holding such an attribute when the attribute's numeric value is below `xsd:Low` or above `xsd:High` of the JSON `xsd:Body` / `xsd:Range` of its `opcua:hasEURange`. Both bounds SHALL be included. Its severity SHALL be warning.

#### Scenario: Inside, on a bound, outside
- **GIVEN** an entity whose attribute `ex:hasTemperature` has an `EURange` with `xsd:Low` 0.0 and `xsd:High` 400.0
- **WHEN** its value is 25.0, 400.0, or 401.0
- **THEN** the rule does not fire for 25.0 and 400.0, and fires for 401.0 with the severity warning

#### Scenario: A variable of a variable
- **GIVEN** an entity whose attribute `ex:hasTemperature` has no `EURange` and a sub-attribute `ex:hasPressure` with an `EURange` with `xsd:Low` 0.0 and `xsd:High` 8.0
- **WHEN** the value of `ex:hasPressure` is 9.0, or 5.0
- **THEN** the rule fires for the entity for 9.0, its text naming `ex:hasPressure`, and does not fire for 5.0

#### Scenario: No type list
- **WHEN** a package whose knowledge holds hundreds of object types is built with the core rule set
- **THEN** the compiled rule holds no condition on the entities' types, and the package deploys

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
The rule `EURange` SHALL raise one alert per entity. Its text SHALL name every attribute of the entity that violates it, by the attribute's IRI, with its range written as `<attribute> not in [<low>, <high>]` and an open side written as `-INF` or `INF`, sorted and joined with `; `. The bounds SHALL be written as numbers read from JSON are written. The text SHALL NOT contain the attribute's value, so that it changes only when the set of violating attributes or their ranges change.

#### Scenario: Two attributes out of range
- **GIVEN** an entity whose `ex:hasTemperature` (range 0 to 400) and `ex:hasPressure` (range 0 to 8) are both out of range, with `ex:` the examples' namespace
- **WHEN** the rule is evaluated
- **THEN** the entity has one alert of the rule with the text `<ex:hasPressure's IRI> not in [0.0, 8.0]; <ex:hasTemperature's IRI> not in [0.0, 400.0]`, in pySHACL, SQLite and Flink

#### Scenario: A new value still out of range
- **GIVEN** the entity's alert above
- **WHEN** `ex:hasTemperature` changes from 401.0 to 450.0
- **THEN** the alert's text does not change

### Requirement: An instance carries the EURange of its declaration
An instance variable with its own non-empty `EURange` SHALL carry that range. An instance variable without one, or with an empty one (no bounds), SHALL carry the `EURange` of the nearest declaration of the variable that has a non-empty one: the declarations of its parent first (a nested declaration in the parent's type, a declaring parent variable), then its type and their supertypes.

#### Scenario: Own range
- **WHEN** a type declares a variable with the range 0.0 to 400.0, and the instance's variable has the range 0.0 to 300.0
- **THEN** the instance's attribute carries 0.0 to 300.0

#### Scenario: Range of the declaration
- **WHEN** a type declares a variable with the range 0.0 to 400.0, and the instance's variable has no `EURange`
- **THEN** the instance's attribute carries 0.0 to 400.0

#### Scenario: A nested declaration
- **WHEN** a pump type declares in its nested functional group the variable `MotorTemperature` with the range 0.0 to 400.0, the group's own type declares no range, and the instance's variable has none
- **THEN** the instance's attribute carries 0.0 to 400.0

#### Scenario: A variable of a variable
- **WHEN** a declared variable's sub-variable has the range 0.0 to 8.0 in the declaration and none in the instance
- **THEN** the instance's sub-attribute carries 0.0 to 8.0

#### Scenario: A range without bounds
- **WHEN** the instance's own `EURange` has neither `Low` nor `High` (they were NaN), and the declaration's is 0.0 to 400.0
- **THEN** the instance's attribute carries 0.0 to 400.0
