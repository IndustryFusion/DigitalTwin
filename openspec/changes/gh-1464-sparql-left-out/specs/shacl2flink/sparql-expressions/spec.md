# Spec Delta

## ADDED Requirements

### Requirement: No SPARQL constraint or rule is left out silently
A build SHALL compile every `sh:sparql` constraint and every `sh:rule` of a package that takes effect in SHACL, or stop with a non-zero status and name it with its shape and the reason. It SHALL name all of them in one build, with either method.

#### Scenario: A target that is not compiled
- **GIVEN** a shape with `sh:targetNode`, `sh:targetObjectsOf`, `sh:target`, or an implicit class target, that holds a SPARQL constraint or a rule
- **WHEN** the package is built with `classic` or with `ladder`
- **THEN** the build exits with a non-zero status, and its output names the shape and the target

#### Scenario: One of two targets
- **GIVEN** a shape with `sh:targetClass` and a second target that is not compiled, `sh:targetNode` or `sh:target`, that holds a SPARQL constraint
- **WHEN** the package is built
- **THEN** the build stops and names the shape and the second target

#### Scenario: Reached through another shape
- **GIVEN** a shape without a target that holds a SPARQL constraint, and a shape with `sh:targetClass` that refers to it with `sh:node`, `sh:and` or `sh:not`
- **WHEN** the package is built
- **THEN** the build stops and names the shape that holds the constraint

#### Scenario: Inside a property shape
- **GIVEN** a shape with `sh:targetClass` whose property shape holds `sh:minCount` and a SPARQL constraint
- **WHEN** the package is built
- **THEN** the build stops and names the shape and the path of the property shape

#### Scenario: A form that is not read
- **GIVEN** a SPARQL constraint without a `sh:message` of its own or without a `sh:select`, a rule that is no SPARQL rule, or a shape without the type `sh:NodeShape`
- **WHEN** the package is built
- **THEN** the build stops and names the shape and what is missing or not supported

#### Scenario: Several at once
- **GIVEN** a package with two constraints that are left out and one query that cannot be compiled
- **WHEN** the package is built
- **THEN** the output of that one build names all three

#### Scenario: Checked without a build
- **WHEN** `make check-queries` runs on a package with a constraint that is left out
- **THEN** it names the same shape and reason as the build, and exits with a non-zero status

### Requirement: What takes no effect in SHACL is not named as left out
A build SHALL NOT name a deactivated SPARQL constraint or rule, one of a deactivated shape, or one of a shape that has no target and that no other shape refers to. A target is `sh:targetClass`, `sh:targetSubjectsOf`, `sh:targetNode`, `sh:targetObjectsOf`, `sh:target`, or the shape being a class itself.

#### Scenario: Without effect
- **GIVEN** a deactivated constraint with `sh:targetNode`, and a shape with a SPARQL constraint, without a target, that no shape refers to
- **WHEN** the package is built
- **THEN** the build succeeds and names neither

#### Scenario: A rule of a shape that only another one applies
- **GIVEN** a shape without a target that holds a rule, and a shape with `sh:targetClass` that refers to it with `sh:node`
- **WHEN** the package is built
- **THEN** the build succeeds and does not name the rule, which SHACL evaluates for no focus node

#### Scenario: A SPARQL target alone
- **GIVEN** a shape whose only target is a `sh:target`, which no other shape refers to, and that holds a SPARQL constraint
- **WHEN** the package is built
- **THEN** the build stops and names the shape and `sh:target`; it does not take the shape for one without a target

## MODIFIED Requirements

### Requirement: The new forms compile with both methods as far as the ladder allows
The classic method SHALL compile sub-attributes, the JSON payload and `ifn:jsonNumber` for SQLite and Flink. With the ladder method, a shape SHALL be compiled by the ladder, or fall back to the classic method where the ladder does not support one of these forms, named with the reason (`shacl2flink/sparql-compilation`).

#### Scenario: The ladder method
- **WHEN** a constraint reading a sub-attribute is built with the ladder method, and the ladder does not support the form
- **THEN** the build succeeds, the shape is compiled by the classic method, and the build names the shape and the sub-attribute

#### Scenario: The classic method
- **WHEN** the rule `EURange` of `uarules-core` is built with the classic method
- **THEN** it compiles for SQLite and Flink

### Requirement: Only the classic method compiles an attribute target
The classic method SHALL compile an attribute target. With the ladder method, a shape with an attribute target SHALL fall back to the classic method, named with the target (`shacl2flink/sparql-compilation`).

#### Scenario: The ladder method
- **WHEN** a shape with `sh:targetSubjectsOf` that the classic method compiles is built with the ladder method
- **THEN** the build succeeds, the shape is compiled by the classic method, and the build names the shape and its target
