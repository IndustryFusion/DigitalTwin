# Spec Delta

## MODIFIED Requirements

### Requirement: Two methods, classic by default
shacl2flink SHALL offer the methods `classic` and `ladder` to compile SPARQL constraints and rules. It SHALL use `classic` unless `ladder` is asked for explicitly, and refuse any other name. With `ladder` asked for, it SHALL compile every shape with `ladder` except the shapes that fall back to `classic` (requirement "A shape the ladder refuses falls back to classic"). The documentation SHALL mark `ladder` as alpha.

#### Scenario: Not asked for
- **WHEN** a KMS is built without naming a method
- **THEN** every SPARQL constraint and rule is compiled into a statement of its own, and no generated file refers to the functions or rows of `ladder`

#### Scenario: Asked for
- **WHEN** a KMS is built with `SPARQL_ENGINE=ladder`
- **THEN** no SPARQL constraint or rule of a shape compiled by `ladder` has a statement of its own, and everything generated from the SHACL property constraints is the same as with `classic`

#### Scenario: Asked for, nothing refused
- **GIVEN** a KMS in which `ladder` supports every SPARQL constraint and rule
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the generated SQL is the same as before shapes could fall back

#### Scenario: Unknown method
- **WHEN** a KMS is built with another name
- **THEN** the build stops with a message naming the methods

## REMOVED Requirements

### Requirement: The ladder fails loud
**Reason**: Replaced by "A shape the ladder refuses falls back to classic". `classic` stays the fallback of the alpha method (#1399), and a KMS with one query the ladder does not support can use it for the rest.
**Migration**: None for a build. A build that stopped with "SPARQL_ENGINE=ladder does not support …" now succeeds with the shape on `classic`, and names it. A query neither method supports still stops the build.

## ADDED Requirements

### Requirement: A shape the ladder refuses falls back to classic
With `ladder`, a shape with a SPARQL constraint or rule which `ladder` does not support SHALL be compiled by `classic`, all its SPARQL constraints and rules, in the same build and into the same validation. The build SHALL name every such shape with what `ladder` does not support in it, all of them in one build. A query which `classic` does not support either SHALL stop the build, with all such queries listed as `classic` lists them.

#### Scenario: A variable predicate
- **GIVEN** a KMS with two shapes with a SPARQL constraint each, one of them with a variable as predicate, `$this ?a [ ngsild:hasValue ?v ]`
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the build succeeds, it names the shape with the variable predicate and the predicate, and the other shape is compiled by `ladder`
- **AND** the alerts of both shapes are those of a build with `SPARQL_ENGINE=classic`

#### Scenario: Two refused shapes
- **WHEN** a KMS with two shapes the ladder refuses for different reasons is built with `SPARQL_ENGINE=ladder`
- **THEN** the build names both shapes, each with its reason

#### Scenario: One refused query of a shape
- **GIVEN** a shape with two SPARQL constraints, one of which `ladder` refuses
- **WHEN** the KMS is built with `SPARQL_ENGINE=ladder`
- **THEN** both constraints of the shape are compiled by `classic`, and the shape raises one alert as with `SPARQL_ENGINE=classic`

#### Scenario: A shape without an IRI
- **GIVEN** a shape which is a blank node, with a SPARQL constraint, a rule, or both, one of which `ladder` refuses
- **WHEN** the KMS is built with `SPARQL_ENGINE=ladder`
- **THEN** all its constraints and rules are compiled by `classic`, with the alerts and attributes of a build with `SPARQL_ENGINE=classic`
- **AND** the build names the shape by a name which is the same in every build

#### Scenario: A query neither method compiled
- **GIVEN** a shape that falls back, of which `classic` compiled fewer SPARQL constraints and rules than it has
- **WHEN** the KMS is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status and names the shape, and never reports that it runs on `classic`

#### Scenario: Refused by both methods
- **WHEN** a KMS with a `UNION` in a SPARQL constraint is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status, and the message names the shape and `UNION`

#### Scenario: A BIND of what the group does not bind
- **WHEN** a KMS with a SPARQL constraint whose `OPTIONAL` holds a `BIND` naming a variable that the `OPTIONAL` does not bind, `BIND(?p AS ?q)` with `?p` an entity or `BIND(?l AS ?k)` with `?l` a value, is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status, and the message names the shape and the `BIND`

#### Scenario: On Flink
- **GIVEN** the end-to-end KMS, whose shapes partly fall back to `classic`
- **WHEN** it is built and deployed with `SPARQL_ENGINE=ladder`
- **THEN** Flink plans the validation, and every alert the end-to-end suites expect with `SPARQL_ENGINE=classic` is raised, also those of the shapes that fall back

### Requirement: The ladder's coverage is reported
A build with `ladder` SHALL report how many of the SPARQL constraints and rules (queries) of the KMS `ladder` compiles out of all, how many of the shapes with SPARQL out of all, and every shape that falls back with its reason. It SHALL print the report and write it into a file of the build's output.

#### Scenario: A build with fallbacks
- **GIVEN** a KMS with 4 shapes with one SPARQL constraint each, one of which `ladder` refuses
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the report says 3 of 4 queries and 3 of 4 shapes, and names the refused shape with its reason

#### Scenario: A build without fallbacks
- **WHEN** a KMS which `ladder` supports completely is built with `SPARQL_ENGINE=ladder`
- **THEN** the report says all queries and all shapes, and names no shape

### Requirement: The deploy names the shapes on classic
The deploy of a validation built with `ladder` SHALL print every shape that runs on `classic`, also when it deploys a build made earlier.

#### Scenario: The deploy names the fallbacks
- **GIVEN** a build with `SPARQL_ENGINE=ladder` with a shape that falls back
- **WHEN** the validation is deployed from it
- **THEN** the deploy's output names the shape and that it runs on `classic`

#### Scenario: Nothing falls back
- **WHEN** a validation built with `SPARQL_ENGINE=ladder` without a fallback, or with `SPARQL_ENGINE=classic`, is deployed
- **THEN** the deploy's output names no shape as running on `classic`

### Requirement: The coverage is documented and shown in CI
The documentation SHALL state the goal of 100 % of the queries compiled by `ladder` and the current coverage of the semantics test suite and of the end-to-end KMS, counted in queries. For the semantics test suite, the queries counted SHALL be those `classic` supports. The build of shacl2flink in CI SHALL show the current coverage of both.

#### Scenario: CI
- **WHEN** the build of shacl2flink runs in CI
- **THEN** its summary shows the coverage of the semantics test suite and of the end-to-end KMS, in queries and in shapes
