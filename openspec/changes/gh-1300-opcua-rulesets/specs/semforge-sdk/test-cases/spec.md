## ADDED Requirements

### Requirement: Tests evaluate the platform's JSON function
When the SemForge SDK runs a package's tests, validates a package, or runs a test case, its SPARQL evaluation SHALL know `ifn:jsonNumber` (namespace `https://industry-fusion.com/functions/v0.9/`) and SHALL give the results shacl2flink specifies for it, so that a rule using it judges the same in SemForge as on the platform.

#### Scenario: A rule set's examples
- **WHEN** `semforge verify --tests` runs the examples of `uarules-core`, whose rule `EURange` reads its bounds with `ifn:jsonNumber`
- **THEN** every example meets its expectations

#### Scenario: A bound that is missing
- **WHEN** a test case holds an attribute whose `EURange` has `xsd:High` 400.0 and no `xsd:Low`, and the value -1000.0
- **THEN** the rule does not fire in the test run

### Requirement: A SPARQL constraint about an attribute is reported for its entity
When a shape with `sh:targetSubjectsOf` has a SPARQL constraint, SemForge SHALL report its results as the platform alerts them: for the entity that holds the attribute (pySHACL's focus node, a blank node), as the node shape's constraint (`<shape>/SPARQLConstraintComponent`), violated when one of the entity's attributes is a solution and conformant otherwise.

#### Scenario: A variable of a variable
- **WHEN** an example holds an entity whose sub-attribute carries an `EURange` and is out of range, and asserts `uarules:EURange/SPARQLConstraintComponent` on the entity
- **THEN** the example meets its expectation, and no result names a blank node or an attribute of the rule

#### Scenario: Coverage
- **WHEN** a rule set's examples hold no entity whose attributes are all in range
- **THEN** the coverage report names the rule as without a conforming example

#### Scenario: Two attributes out of range
- **WHEN** two attributes of one entity are out of their `EURange`
- **THEN** SemForge reports one violated result for the entity and the constraint, its message naming both

#### Scenario: Another constraint of the shape
- **WHEN** a shape with `sh:targetSubjectsOf` also has an `sh:property` constraint
- **THEN** its results and its expected constraints are the entity's too, and the report is complete
