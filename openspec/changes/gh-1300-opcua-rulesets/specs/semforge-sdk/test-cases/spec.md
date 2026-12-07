## ADDED Requirements

### Requirement: Tests evaluate the platform's JSON function
When the SemForge SDK runs a package's tests, validates a package, or runs a test case, its SPARQL evaluation SHALL know `ifn:jsonNumber` (namespace `https://industry-fusion.com/functions/v0.9/`) and SHALL give the results shacl2flink specifies for it, so that a rule using it judges the same in SemForge as on the platform.

#### Scenario: A rule set's examples
- **WHEN** `semforge verify --tests` runs the examples of `uarules-core`, whose rule `EURange` reads its bounds with `ifn:jsonNumber`
- **THEN** every example meets its expectations

#### Scenario: A bound that is missing
- **WHEN** a test case holds an attribute whose `EURange` has `xsd:High` 400.0 and no `xsd:Low`, and the value -1000.0
- **THEN** the rule does not fire in the test run
