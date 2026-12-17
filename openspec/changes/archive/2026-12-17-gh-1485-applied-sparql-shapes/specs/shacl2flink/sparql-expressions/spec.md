## MODIFIED Requirements

### Requirement: No SPARQL constraint or rule is left out silently
A build SHALL compile every `sh:sparql` constraint and every `sh:rule` of a package that takes effect in SHACL, or stop with a non-zero status and name it with its shape and the reason. A constraint that SHACL also evaluates for nodes another shape passes to its shape SHALL be compiled for those nodes or be named, with both shapes and the way one applies the other. It SHALL name all of them in one build, with either method.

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

#### Scenario: Applied by another shape with other nodes
- **GIVEN** a shape with `sh:targetClass` that holds a SPARQL constraint, and a shape with another `sh:targetClass` that applies it with `sh:node` or `sh:and`
- **WHEN** the package is built with `classic` or with `ladder`
- **THEN** the build exits with a non-zero status, and its output names both shapes, the way one applies the other, and a further `sh:targetClass` as the way out

#### Scenario: A connective decides with it
- **GIVEN** a shape that applies a shape with a SPARQL constraint with `sh:or`, `sh:xone`, `sh:not` or `sh:qualifiedValueShape`, both for the same class
- **WHEN** the package is built
- **THEN** the build stops and names both shapes and the connective

#### Scenario: A connective further up
- **GIVEN** a shape with `sh:not` of a shape without a target, which applies a shape with a SPARQL constraint with `sh:node`, and the first and the last for the same class
- **WHEN** the package is built
- **THEN** the build stops and names the first and the last shape and the connective

#### Scenario: Several shapes apply it
- **GIVEN** a shape with a SPARQL constraint that two other shapes apply to nodes of other classes
- **WHEN** the package is built
- **THEN** the constraint is named once, with both shapes

## ADDED Requirements

### Requirement: Nodes that are checked anyway are not named
A build SHALL NOT name a compiled SPARQL constraint because other shapes apply its shape, when no way from a shape with a target to it uses `sh:or`, `sh:xone`, `sh:not` or `sh:qualifiedValueShape`, and every node passed belongs to a `sh:targetClass` of the shape that holds the constraint, or to a subclass of one by the `rdfs:subClassOf` of the shapes and the knowledge together. The class of a property's values is the property shape's `sh:class`.

#### Scenario: The same class
- **GIVEN** two shapes with the same `sh:targetClass`, one applying the other with `sh:node`, and a SPARQL constraint in the applied one
- **WHEN** the package is built
- **THEN** the build succeeds, and an entity that violates the constraint raises its alert

#### Scenario: A subclass
- **GIVEN** the applying shape has a class as target that is a subclass of the applied shape's target class, declared in the shapes only, or in the knowledge only
- **WHEN** the package is built with `classic` or with `ladder`
- **THEN** the build succeeds, and an entity of the subclass that violates the constraint raises its alert

#### Scenario: The class of the values
- **GIVEN** a property shape with `sh:class` that applies a shape with the same `sh:targetClass` with `sh:node`
- **WHEN** the package is built
- **THEN** the build succeeds
- **AND WHEN** the property shape has no `sh:class`
- **THEN** the build stops and names both shapes

#### Scenario: Through a shape in between
- **GIVEN** a shape with `sh:targetClass` that applies a shape without a target, which applies a shape with the same `sh:targetClass` and a SPARQL constraint, each with `sh:node`
- **WHEN** the package is built
- **THEN** the build succeeds
