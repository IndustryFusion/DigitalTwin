# shacl2flink/sparql-compilation Specification

## Purpose
Defines the methods shacl2flink has to compile the SPARQL constraints (`sh:sparql`) and rules (`sh:rule`) of a KMS, how one is chosen, what they report alike, and how the alpha method scales and fails.

## Requirements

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

### Requirement: The methods report the same
For every query both methods support, `ladder` SHALL give the alerts (resource, event, severity, text) and the constructed attributes (identifier, entity, name, kind, value) which `classic` gives on the same data, including an `ok` alert for every instance of the target class without a violation, whether it is deleted or not.

#### Scenario: The test models
- **WHEN** the models of the SQL tests with SPARQL constraints or rules are validated with both methods
- **THEN** alerts and constructed attributes are equal for every model

#### Scenario: Streamed changes
- **WHEN** attributes are changed and deleted, and entities deleted, while the validation runs on Flink
- **THEN** after the last change both methods have written the same current alerts and attributes

#### Scenario: Optional patterns first
- **GIVEN** a constraint which starts with two `OPTIONAL` patterns, a minimum and a maximum, and compares a value with them
- **WHEN** an entity has the value and only one of the two, and the value violates it
- **THEN** both methods report the violation

#### Scenario: Text of an alert
- **GIVEN** a constraint whose message contains a value of an attribute, a value of the knowledge and the result of `CONCAT`
- **WHEN** it is violated
- **THEN** the text of the alert is the same with both methods, character by character

#### Scenario: Deleted entity
- **GIVEN** an alert for an entity
- **WHEN** the entity is deleted
- **THEN** the alert turns to `ok`

#### Scenario: Another name, a re-read, a certain entity
- **WHEN** a constraint gives an entity another name with `BIND`, reads an attribute again after an `OPTIONAL` that reads it, or names an entity by its IRI inside an `OPTIONAL`
- **THEN** both methods report the entities SPARQL finds

### Requirement: The ladder job does not grow with the queries
With `ladder`, the number of joins and statements of the validation job SHALL depend on the query needing the most levels and on which kinds of results the KMS has, and SHALL NOT depend on the number of queries.

#### Scenario: More queries
- **WHEN** queries which need no more levels than the existing ones, over the same attributes and knowledge, are added to a KMS
- **THEN** the generated SQL is the same, and only the delivered rows are more

### Requirement: Values in the ladder are those of classic
With `ladder`, a value SHALL be compared, computed and written as `classic` compiles it (`shacl2flink/sparql-expressions`, `shacl2flink/literal-datatypes`). A literal keeps its datatype: two numbers compare by value, two texts by their characters, and a text and a number are never equal and not ordered. An IRI and a literal SHALL NOT be equal.

#### Scenario: Numbers
- **WHEN** a `FILTER` compares the values `9` and `10` without a cast
- **THEN** `9` is less than `10`

#### Scenario: A text and a number
- **GIVEN** an entity whose limit is the number `10`
- **WHEN** a `FILTER` compares `STR(?limit)` with the number `10` by `=`, by `!=` and by `<`
- **THEN** `=` does not hold, `!=` holds, and `<` is an error, so its `FILTER` does not hold, with both methods

#### Scenario: A computed number
- **WHEN** a query binds `STR(xsd:float(?limit))` for a limit of `10`
- **THEN** both methods give the same text for it

### Requirement: Errors in the ladder are those of SPARQL
With `ladder`, an error in a condition SHALL make `IF` and what is built from it unbound, and `&&` and `||` SHALL decide as SPARQL does when one operand is an error.

#### Scenario: An error in a condition
- **GIVEN** a variable bound in an `OPTIONAL` only, without a value for an entity
- **WHEN** it is compared inside the condition of an `IF`
- **THEN** the `IF` is unbound for that entity, with both methods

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

### Requirement: The ladder compiles a FILTER inside OPTIONAL
With `ladder`, a `FILTER` inside an `OPTIONAL` SHALL be the condition of that optional join, as in SPARQL: a solution of the outer pattern keeps the optional part only together with a match for which the condition holds, and otherwise keeps none of it. The condition MAY read variables of both sides. An error in it SHALL count as not holding. The alerts SHALL be those of `classic`, and the number of joins of the validation job SHALL NOT grow.

#### Scenario: The condition reads the outer pattern
- **GIVEN** a constraint `$this ex:limit [ ngsild:hasValue ?l ] . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > ?l) } FILTER(!bound(?v))`
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder` and validated
- **THEN** the ladder compiles it, and an entity whose speed is not above its limit is a violation, as with `SPARQL_ENGINE=classic`

#### Scenario: A match that fails the condition
- **GIVEN** an entity with a speed of 50 and a constraint `OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] . FILTER(?v > 100) } $this ex:speed [ ngsild:observedAt ?t ]`
- **WHEN** it is validated with `SPARQL_ENGINE=ladder`
- **THEN** the entity is a solution with `?v` unbound, as with `SPARQL_ENGINE=classic`

#### Scenario: An optional inside an optional
- **WHEN** a constraint holds `OPTIONAL { … OPTIONAL { … FILTER(e) } }` with `e` reading the outer optional's variable
- **THEN** the ladder compiles it, with the alerts of `SPARQL_ENGINE=classic`

#### Scenario: An error in the condition
- **GIVEN** a condition which compares a text with a number
- **WHEN** it is evaluated for a match
- **THEN** that match is not kept, in Python and in Flink alike

#### Scenario: The job keeps its joins
- **WHEN** queries with a `FILTER` inside `OPTIONAL` are added to a KMS built with `SPARQL_ENGINE=ladder`, needing no more levels than its other queries
- **THEN** the number of joins of the validation job does not change

### Requirement: The ladder compiles the casts to xsd:double and xsd:decimal
With `ladder`, `xsd:double(x)` and `xsd:decimal(x)` SHALL give the number of `x` when `x` is a number or a text which reads as one, and be unbound otherwise. A cast result SHALL compare by value, and be written by value: a whole number without a fraction, any other value as a plain decimal. The alerts SHALL be those of `classic`.

#### Scenario: A cast in a comparison
- **GIVEN** a constraint `$this ex:speed [ ngsild:hasValue ?v ] . FILTER(xsd:double(?v) > 9.5)`
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder` and validated
- **THEN** the ladder compiles it, and an entity with a speed above 9.5 is a violation, as with `SPARQL_ENGINE=classic`

#### Scenario: A decimal cast against a variable
- **GIVEN** a constraint comparing `xsd:decimal(?v)` with another attribute's value
- **WHEN** it is validated with `SPARQL_ENGINE=ladder`
- **THEN** the alerts are those of `SPARQL_ENGINE=classic`

#### Scenario: Not a number
- **GIVEN** an attribute whose value is the text `abc`
- **WHEN** a condition reads `xsd:double` of it
- **THEN** the cast is unbound and the condition does not hold, with both methods, in SQLite and in Flink alike

#### Scenario: The text of a cast
- **WHEN** `STR(xsd:double(?v))` is computed for the values `10` and `9.50`
- **THEN** it gives `10` and `9.5`, in Python and in Flink alike

### Requirement: The ladder compiles FILTER-only patterns and a subclass end set by a FILTER
With `ladder`, a group of a SPARQL constraint without a triple pattern SHALL have one solution per focus node of the shape, to which its FILTERs apply; the focus nodes are the instances of its target class. An end of `rdfs:subClassOf*` that only a `FILTER(?v = <IRI>)` of its group sets SHALL be compiled as that IRI. Both SHALL give the alerts which `classic` gives.

#### Scenario: An attribute is missing
- **GIVEN** a constraint `FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] }`
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder`
- **THEN** the ladder compiles it, no shape falls back to `classic` for it, and the instances without `ex:speed` are its violations, as with `SPARQL_ENGINE=classic`

#### Scenario: A subclass end set by a FILTER
- **GIVEN** a constraint `$this ex:open [ ngsild:hasValue ?kind ] . ?kind rdfs:subClassOf* ?super . FILTER(?super = ex:Base)`
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder`
- **THEN** the ladder compiles it, and an instance whose value is `ex:Base` or a subclass of it is a violation, as with `SPARQL_ENGINE=classic`

#### Scenario: Inside NOT EXISTS
- **GIVEN** a constraint whose `FILTER NOT EXISTS` holds `?s rdfs:subClassOf* ?c . FILTER(?c = ex:on)`
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder`
- **THEN** the ladder compiles it, with the alerts of `SPARQL_ENGINE=classic`

#### Scenario: An attribute as the focus node
- **GIVEN** a shape with `sh:targetSubjectsOf`, whose focus nodes are attributes, and a constraint of FILTERs only
- **WHEN** a KMS with it is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status and names the shape and its target, as neither method compiles it

#### Scenario: Bound in an OPTIONAL only
- **GIVEN** a constraint in which only an `OPTIONAL` holds the `rdfs:subClassOf*` whose end the FILTER sets
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the ladder refuses it, as the end may be unbound there

#### Scenario: Bound elsewhere too
- **GIVEN** a constraint in which `?super` is also bound by another triple pattern of the group, or by the pattern around a `FILTER NOT EXISTS`
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the FILTER compares as before, and the alerts are those of `SPARQL_ENGINE=classic`
