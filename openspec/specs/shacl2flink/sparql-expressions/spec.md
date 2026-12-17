# shacl2flink/sparql-expressions Specification

## Purpose
Defines which SPARQL expressions of a package shacl2flink compiles, what a
compiled expression answers, and what is reported about one that cannot be
compiled.

## Requirements

### Requirement: Every expression that cannot be compiled is reported
A build SHALL report every `sh:select` and `sh:construct` of the package that it cannot compile, in one run, together with the shapes it cannot compile. The build SHALL then stop with an error, without a stack trace, and write no validation.

#### Scenario: Two expressions of two shapes
- **WHEN** a package is built that holds one expression that compiles and two that do not, of different shapes
- **THEN** the build fails and reports both, each with its shape, target, message, file, line, reason and query, and does not report the first
- **AND** no validation is written

#### Scenario: A rule
- **WHEN** the `sh:construct` of a rule cannot be compiled
- **THEN** it is reported like a constraint

#### Scenario: A failure nobody foresaw
- **WHEN** the compiler fails on an expression for a reason it does not handle
- **THEN** the expression is reported like the others, as a defect of the compiler

### Requirement: A report leads to the expression
The report of an expression SHALL name the shape, the target class, the constraint's message, the file and line of the query where the file holds it as written, the reason, the pattern that is the reason where there is one, and the query without its prefixes.

#### Scenario: The place
- **WHEN** an expression is reported
- **THEN** the report names its shape, target and message, and the line of the file at which the query starts

#### Scenario: The pattern that is the reason
- **WHEN** one pattern of a query cannot be translated
- **THEN** the report shows that pattern

### Requirement: The check needs no build
There SHALL be a command that reports the same for a shapes file without building the package, and that fails when there is a report. It SHALL also report about one expression that is given to it and in no file, and SHALL offer the report in a machine-readable form.

#### Scenario: A shapes file
- **WHEN** the command runs on a shapes file with one expression that cannot be compiled
- **THEN** it reports that expression and fails

#### Scenario: Nothing to report
- **WHEN** every expression of the file can be compiled
- **THEN** the command says so and succeeds

#### Scenario: A draft
- **WHEN** the command is given a query, its kind and its target class
- **THEN** it reports about that query only

### Requirement: An attribute is recognised by the pattern that reads it
An expression SHALL read the value of an attribute as `?entity <attribute> [ ngsild:hasValue ?v ]`, its target as `?entity <attribute> [ ngsild:hasObject ?o ]` and its time as `[ ngsild:observedAt ?t ]` together with one of them. This SHALL hold whether or not a shape declares the attribute, and whether or not that shape has a target class.

#### Scenario: An attribute declared by a shape without a target class
- **WHEN** a query reads a relationship that only a shape without a target class declares
- **THEN** it compiles, and finds the entities that have the relationship

#### Scenario: An attribute no shape declares
- **WHEN** a query reads the value of an attribute that no shape declares
- **THEN** it compiles, and an IRI and a literal are each found as what they are

### Requirement: An attribute may be read in several ways
The attribute instance MAY be named by a variable, MAY hold several payloads, and MAY be skipped by a path; a constant MAY stand for the variable of a value or a target. Each SHALL answer what the form with one variable in each instance answers.

#### Scenario: A named instance
- **WHEN** a query says `?entity <attribute> ?a . ?a ngsild:hasValue ?v`
- **THEN** it answers what `?entity <attribute> [ ngsild:hasValue ?v ]` answers

#### Scenario: Several at once
- **WHEN** a query says `?entity <attribute> [ ngsild:hasValue ?v ; ngsild:observedAt ?t ]`
- **THEN** it answers what the two patterns on the same attribute answer

#### Scenario: The time in a pattern of its own
- **WHEN** a query reads the value and, in another pattern on the same attribute of the same entity, the time
- **THEN** both are of the same instance

#### Scenario: A path
- **WHEN** a query says `?entity <attribute>/ngsild:hasValue ?v`
- **THEN** it answers what `?entity <attribute> [ ngsild:hasValue ?v ]` answers

#### Scenario: A constant
- **WHEN** a query says `?entity <attribute> [ ngsild:hasValue <constant> ]`, or `ngsild:hasObject` with an IRI
- **THEN** it finds the entities whose attribute has that value or target

#### Scenario: A constant target that does not exist
- **WHEN** a query says `?entity <attribute> [ ngsild:hasObject <iri> ]`, and no entity has that IRI
- **THEN** it finds the entities whose attribute has that target

#### Scenario: A time is there
- **WHEN** a query reads the time of an attribute, and the instance has none
- **THEN** there is no solution

### Requirement: A target that is read is an entity
A variable for the target of a relationship SHALL stand for an entity that exists, as a deleted target is one that a constraint has to notice.

#### Scenario: The target was deleted
- **WHEN** a query says `?entity <attribute> [ ngsild:hasObject ?target ]`, and the target does not exist
- **THEN** there is no solution

### Requirement: The predicate of an attribute may be a variable
`?entity ?attribute [ ngsild:hasValue ?v ]` SHALL read every Property of the entity, and `?entity ?attribute [ ngsild:hasObject ?o ]` every Relationship, with the name of the attribute as the variable's value. The name SHALL be usable like any IRI: compared, and looked up in the knowledge, before or after the attribute is read.

#### Scenario: Any attribute with a value
- **WHEN** a query reads `$this ?attribute [ ngsild:hasValue ?v ]` and filters on `?v`
- **THEN** it finds the entities with any Property of such a value

#### Scenario: By name
- **WHEN** it filters on `?attribute` with `=`, `IN` or `NOT IN`
- **THEN** only the attributes of those names count

#### Scenario: By the knowledge
- **WHEN** the query says something about `?attribute` that the knowledge holds for some attributes
- **THEN** only those attributes count

#### Scenario: Any relationship to the target
- **WHEN** a query says `?other ?relationship [ ngsild:hasObject $this ]`
- **THEN** it finds the entities that another entity refers to by any relationship

### Requirement: A compiled expression answers what SPARQL answers
A constraint SHALL report an entity exactly when the query, with `$this` bound to it, has a solution, for every supported form and whatever the first pattern of the query is, also for a class that the knowledge does not declare. The offline checks and Flink SHALL agree.

#### Scenario: OPTIONAL first
- **WHEN** a query starts with an `OPTIONAL` and compares what it reads with what a later pattern reads
- **THEN** it answers the same as with the `OPTIONAL` last

#### Scenario: Only a NOT EXISTS
- **WHEN** a query consists of one `FILTER NOT EXISTS`
- **THEN** it finds the entities of the target class for which the pattern has no solution

#### Scenario: The same attribute inside
- **WHEN** a query reads an attribute and, in an `EXISTS` or `NOT EXISTS`, the same attribute with another condition
- **THEN** the inner pattern looks for an instance of its own

#### Scenario: OPTIONAL with a FILTER
- **WHEN** an `OPTIONAL` holds a pattern and a `FILTER` that fails
- **THEN** the entity stays, without what the `OPTIONAL` would give

#### Scenario: OPTIONAL with several patterns
- **WHEN** an `OPTIONAL` reads two attributes of an entity that has one of them
- **THEN** the entity stays, without either

#### Scenario: Conditions
- **WHEN** a query combines conditions with `&&`, `||`, `!`, `BOUND`, `IN` or `NOT IN`
- **THEN** they hold as SPARQL says

#### Scenario: The knowledge
- **WHEN** a query reads the knowledge with `<a>/<b>`, `^<a>` or `rdfs:subClassOf*`
- **THEN** it answers what these paths say

#### Scenario: A class the knowledge does not name
- **WHEN** a query walks `rdfs:subClassOf*` to or from a class that the knowledge does not name as a class, such as a value an attribute holds
- **THEN** the path holds for that class itself, its zero-length step, as for a class the knowledge names

#### Scenario: A target class the knowledge does not declare
- **WHEN** the target class of a constraint is not declared by the knowledge
- **THEN** the entities of that class are validated, and an entity for which the query has a solution is reported

#### Scenario: A rule on a target class the knowledge does not declare
- **WHEN** the target class of a rule is not declared by the knowledge
- **THEN** the rule writes its attributes for the entities of that class for which the query has a solution

#### Scenario: A variable without a value
- **WHEN** a condition compares a variable that an `OPTIONAL` gave no value, also negated
- **THEN** that comparison holds neither way, and `!bound(?v) || ?v > 5` holds for the entity

#### Scenario: Another name
- **WHEN** a query gives a value, or a number it computes, another name with `BIND`
- **THEN** it is compared under that name as what it is

#### Scenario: An IRI from the knowledge
- **WHEN** a query reads an IRI from the knowledge and then asks, also in an `EXISTS` or `OPTIONAL`, for an attribute with that IRI as its value
- **THEN** the attributes with that value are found

#### Scenario: One value in two places
- **WHEN** a query reads one variable from two attributes
- **THEN** there is a solution only where both hold the same value

#### Scenario: A certain entity
- **WHEN** a query names an entity by its IRI and reads an attribute of it
- **THEN** the attribute of that entity is read

#### Scenario: A value a rule writes
- **WHEN** a rule writes a value of an attribute that is an IRI in one shape and a literal in another
- **THEN** it is written as what the value is

#### Scenario: An entity compared
- **WHEN** a query compares an entity with an IRI or with another entity
- **THEN** they are equal exactly when they are the same

#### Scenario: An entity under another name
- **WHEN** a query gives an entity another name with `BIND(?p AS ?q)` and reads an attribute of `?q`, uses `?q` as the target of a relationship, or compares `?q`
- **THEN** it answers as if `?p` were written instead of `?q`

#### Scenario: Read again after an OPTIONAL
- **WHEN** a query reads an attribute in an `OPTIONAL` and reads it again after the `OPTIONAL`, and the two reads share no variable but the entity
- **THEN** the second read is a pattern of its own: the entity is found when it has an instance of the attribute that matches the second read, whether the `OPTIONAL` found one or not

#### Scenario: A certain entity in an OPTIONAL
- **WHEN** a query names an entity by its IRI inside an `OPTIONAL` or a group and reads an attribute of it
- **THEN** the attribute of that entity is read, whatever entity the rest of the query is about

#### Scenario: On Flink
- **WHEN** queries of these forms run as constraints on Flink, on entities written through the context broker
- **THEN** the alerts are those of the entities SPARQL finds, also for a target class that the knowledge does not declare

### Requirement: Numbers are compared as numbers
In `<`, `<=`, `>` and `>=`, and in `=`, `!=`, `IN` and `NOT IN` with a numeric constant or a cast to a number, a value SHALL be compared as the number its text is: an optional sign, digits with an optional decimal point, and an optional exponent. A string whose text is a number SHALL be compared as that number, since the platform sends both alike.

#### Scenario: Two values
- **WHEN** a query asks for `?v > ?w`, and an entity has the values 9 and 10
- **THEN** it is not found, and with the values 10 and 9 it is

#### Scenario: A constant
- **WHEN** a query asks for `?v = 7`, and an entity has the declared double `"7.0"`
- **THEN** it is found

#### Scenario: A constant in a pattern
- **WHEN** a query says `?entity <attribute> [ ngsild:hasValue 7 ]`, and the value is the declared double `"7.0"`, or `"10"` and the value is the plain number 10
- **THEN** the entity is found, as with `FILTER(?v = 7)` and `FILTER(?v = "10")`: the platform keeps no datatype for a plain value

### Requirement: A text is not compared with a number
A value whose text is no number SHALL make a comparison with a number false, `!=` included. Two values whose texts are no numbers SHALL be compared as texts.

#### Scenario: A text
- **WHEN** a query asks for `?v > 5` or `?v != 5`, and the value is the text `abc`
- **THEN** the entity is not found

#### Scenario: Two texts
- **WHEN** a query asks for `?v > "abc"`, and the value is the text `abd`
- **THEN** the entity is found

#### Scenario: A text that a program might read as a number
- **WHEN** the value is the text `5d`, `0x10` or ` 5 `
- **THEN** it is no number, on the offline checks and on Flink

### Requirement: What is not supported is refused by name
An expression that uses something that is not supported SHALL NOT be compiled, and the reason SHALL name it.

#### Scenario: An attribute read otherwise
- **WHEN** a query reads an attribute without its instance, a variable predicate without an attribute instance, a sub-attribute of a sub-attribute, a value of a sub-attribute without the sub-attribute's instance or a path, a variable predicate for a sub-attribute, another member of an instance, one instance of two attributes, or two values or two targets of one attribute of an entity outside of an `EXISTS` or `NOT EXISTS`
- **THEN** it is not compiled, and the reason names it

#### Scenario: Parts of SPARQL
- **WHEN** a query uses `UNION`, `MINUS`, `VALUES`, a sub-select, or a path or function that is not supported
- **THEN** it is not compiled, and the reason names it

#### Scenario: Forms that would answer otherwise
- **WHEN** a query gives an entity another name with `BIND`, uses one variable for a value of an attribute and a literal of the knowledge outside a blank node, reads an attribute again after an `OPTIONAL` that reads it, names an entity by its IRI in an `OPTIONAL` or a group, or holds a constant inside a blank node of the knowledge
- **THEN** it is not compiled, and the reason names it

#### Scenario: Loose ends
- **WHEN** a query uses a variable nothing binds, patterns that are not connected with the target, an `OPTIONAL` whose patterns are connected with each other only through something outside of it, an `OPTIONAL` with a `FILTER` around patterns on attributes that are read before it, or a blank node as a subject that nothing points at
- **THEN** it is not compiled, and the reason names it

### Requirement: The supported forms are documented
The documentation of shacl2flink SHALL list the supported forms and those that are not, how numbers are compared, that this differs from a comparison of texts, and how an expression is checked without a build.

#### Scenario: Reading the documentation
- **WHEN** an author reads the documentation of SPARQL expressions
- **THEN** it says which forms compile, how numbers are compared and how to check an expression

### Requirement: Functions on texts
shacl2flink SHALL compile `CONCAT` and `STR` in SPARQL constraints and rules, also nested in each other and in `IF`, for SQLite and for Flink. The result SHALL be the text SPARQL gives: the arguments in their order, each with all of its characters; `STR` of an IRI is the IRI, of a literal its text. An unbound argument SHALL make the result unbound. A number is written as the platform holds it.

#### Scenario: A message of a constraint
- **GIVEN** a constraint with `sh:message "{?text}"` which binds `?text` to `CONCAT("Max violation: ", STR(?value), " > ", STR(?max))`
- **WHEN** an entity violates it with the value 11 and the maximum 10
- **THEN** the text of its alert contains `Max violation: 11 > 10`

#### Scenario: Delimiters inside a text
- **WHEN** an argument is a text with `<`, `>`, a quote or a brace in it
- **THEN** the result contains it unchanged

#### Scenario: Chosen text
- **WHEN** an argument of `CONCAT` is `IF(BOUND(?min) && ?value < ?min, CONCAT(" < ", STR(?min)), CONCAT(" > ", STR(?max)))`
- **THEN** the result contains the text of the branch whose condition holds

#### Scenario: Unbound argument
- **GIVEN** a variable bound in an `OPTIONAL` only
- **WHEN** it is an argument of `CONCAT` and has no value for an entity
- **THEN** the result is unbound for that entity

#### Scenario: IRI
- **WHEN** `STR` is given an IRI
- **THEN** the result is the IRI as a text, without `<` and `>`

#### Scenario: In a filter and in a rule
- **WHEN** `STR` or `CONCAT` is compared in a `FILTER`, or its result is the value a rule constructs
- **THEN** it is compared, or written, as that text

### Requirement: A sub-attribute of an attribute may be read
An expression SHALL read a sub-attribute of an attribute instance as `?a <sub-attribute> ?s`, where `?a` is the attribute instance (a named instance or a blank node) and `?s` the sub-attribute instance, and SHALL read the sub-attribute's payloads as it reads an attribute's. The sub-attribute SHALL be the one under that attribute instance of that entity, and no sub-attribute of another attribute or entity.

#### Scenario: The value of a sub-attribute
- **WHEN** a query says `$this ex:hasTemperature [ ngsild:hasValue ?v ; ex:hasLimit [ ngsild:hasValue ?l ] ]` and filters `?v > ?l`
- **THEN** it finds the entities whose `hasTemperature` value exceeds its own `hasLimit`, and not those where only another attribute's `hasLimit` is lower

#### Scenario: Through a path
- **WHEN** a query says `?a ex:hasLimit/ngsild:hasValue ?l` on an attribute instance `?a`
- **THEN** it answers what `?a ex:hasLimit [ ngsild:hasValue ?l ]` answers

#### Scenario: With a variable attribute
- **WHEN** a query says `$this ?attribute ?a . ?a ngsild:hasValue ?v . ?a ex:hasLimit ?s . ?s ngsild:hasValue ?l`
- **THEN** it finds, for each entity, every attribute that has the sub-attribute `hasLimit`, with that attribute's name in `?attribute`

### Requirement: The new forms compile with both methods as far as the ladder allows
The classic method SHALL compile sub-attributes, the JSON payload and `ifn:jsonNumber` for SQLite and Flink. With the ladder method, a shape SHALL be compiled by the ladder, or fall back to the classic method where the ladder does not support one of these forms, named with the reason (`shacl2flink/sparql-compilation`).

#### Scenario: The ladder method
- **WHEN** a constraint reading a sub-attribute is built with the ladder method, and the ladder does not support the form
- **THEN** the build succeeds, the shape is compiled by the classic method, and the build names the shape and the sub-attribute

#### Scenario: The classic method
- **WHEN** the rule `EURange` of `uarules-core` is built with the classic method
- **THEN** it compiles for SQLite and Flink

### Requirement: The JSON payload may be read
An expression SHALL read the payload of a `JsonProperty` attribute or sub-attribute as `?x ngsild:hasJSON ?j`. A variable bound to a JSON payload SHALL be usable as the argument of `ifn:jsonNumber` and in `BOUND`; any other use SHALL be refused by name.

#### Scenario: JSON of a sub-attribute
- **WHEN** a query says `?a ex:hasRange [ ngsild:hasJSON ?j ]` and binds `ifn:jsonNumber(?j, "low")`
- **THEN** it compiles, for SQLite and Flink

#### Scenario: JSON compared as a text
- **WHEN** a query filters `?j = "{}"`
- **THEN** it is not compiled, and the reason names the JSON payload

### Requirement: A number is read from JSON by its keys
`ifn:jsonNumber(?json, "key1", "key2", …)`, with `ifn:` the namespace `https://industry-fusion.com/functions/v0.9/`, SHALL give the value found in the JSON object `?json` by following the keys in order, as an `xsd:double`. The value SHALL be a JSON number, or a JSON string whose text is a number as shacl2flink compares numbers. A missing key, a value of another kind, or text that is not a JSON object SHALL make the result unbound.

#### Scenario: Present
- **WHEN** `?json` is `{"xsd:Body": {"xsd:Range": {"xsd:Low": 0.0, "xsd:High": 400.0}}}` and the keys are `"xsd:Body", "xsd:Range", "xsd:High"`
- **THEN** the result is 400.0

#### Scenario: Missing or not a number
- **WHEN** the key path ends at a missing key, at an object, or at the text `"abc"`, or `?json` is no JSON
- **THEN** the result is unbound

### Requirement: The text of a number read from JSON
`STR` of a result of `ifn:jsonNumber` with at most 15 significant digits SHALL be the same text in pySHACL, SQLite and Flink: for a number whose magnitude is 0, or at least 0.001 and below 10 000 000, the decimal form with at least one digit after the point and no exponent (`400` and `4e2` give `400.0`, `0.5` gives `0.5`, `-2` gives `-2.0`); for other magnitudes, a decimal form with one digit before the point and an exponent written `E` (`1e8` gives `1.0E8`, `1e-4` gives `1.0E-4`).

#### Scenario: An integer, a decimal and an exponent
- **WHEN** the bound read is the JSON `400`, `400.0`, or `4e2`
- **THEN** `STR` of the result is `400.0` in each engine

#### Scenario: A large number
- **WHEN** the bound read is `1e8`, or `1e-4`
- **THEN** `STR` of the result is `1.0E8`, or `1.0E-4`, in each engine

### Requirement: Numbers with more digits
For a result of `ifn:jsonNumber` with more than 15 significant digits, the texts MAY differ between engines; the verdicts of comparisons with it SHALL NOT.

#### Scenario: Seventeen digits
- **WHEN** the bound read is `0.30000000000000004` and the value is 0.3
- **THEN** each engine judges the value below the bound

### Requirement: The JSON function is the same everywhere
The keys of `ifn:jsonNumber` SHALL be constant strings. The function SHALL give the same results in SQLite, in Flink, and in pySHACL where the platform's tools register it.

#### Scenario: A key that is not constant
- **WHEN** a key is a variable
- **THEN** the query is not compiled, and the reason names `ifn:jsonNumber`

#### Scenario: Three engines
- **WHEN** shacl2flink's pySHACL comparison runs a fixture whose constraint uses `ifn:jsonNumber`
- **THEN** SQLite, Flink and pySHACL give the same verdicts

### Requirement: The text of an alert lists every violation when the message names a variable
For a SPARQL constraint whose `sh:message` names a variable, the text of an entity's alert SHALL be the distinct messages of all its solutions, sorted as texts and joined with `; `, in SQLite and in Flink alike. For a constraint whose `sh:message` names no variable, the text SHALL be the message, as before. A solution that changes without changing its message SHALL NOT change the text. The ladder method SHALL give the same text as the classic method.

#### Scenario: Two solutions
- **GIVEN** a constraint with `sh:message "{?attribute} too high"`
- **WHEN** an entity has two solutions, for `ex:b` and `ex:a`
- **THEN** its alert's text is `<ex:a's IRI> too high; <ex:b's IRI> too high`, in SQLite and in Flink

#### Scenario: Constant message
- **WHEN** a constraint with `sh:message "Too high"` has two solutions for an entity
- **THEN** its alert's text is `Too high`

#### Scenario: The ladder method
- **WHEN** the constraint with two solutions above is built with the ladder method
- **THEN** its alert's text is the one the classic method gives

#### Scenario: A solution changes
- **GIVEN** the entity with two solutions above, in the streaming job
- **WHEN** the value behind the solution for `ex:a` changes and the solution remains
- **THEN** the alert's text stays the same

### Requirement: A deactivated shape's SPARQL is not compiled
A node shape with `sh:deactivated true` SHALL contribute no statement for its `sh:sparql` constraints and its `sh:rule` rules, with either method, so that no alert of it is raised and no attribute constructed. A shape without `sh:deactivated`, or with `false`, SHALL be compiled as before.

#### Scenario: A deactivated constraint
- **GIVEN** a SPARQL constraint whose shape carries `sh:deactivated true`
- **WHEN** a model that violates it is validated in SQLite and in the streaming job, with the classic and with the ladder method
- **THEN** no alert of the shape is raised, as pySHACL reports none

#### Scenario: A deactivated rule
- **WHEN** a shape with an `sh:rule` carries `sh:deactivated true`
- **THEN** the rule constructs no attribute

### Requirement: An attribute may be the focus node of a SPARQL constraint
A SPARQL constraint of a shape with `sh:targetSubjectsOf <s>` SHALL validate the attributes that carry the sub-attribute `<s>`, at any depth, of entities of any type. `$this` SHALL be such an attribute, read as an attribute instance, and `?owner ?attribute $this` SHALL bind `?attribute` to its name.

#### Scenario: At any depth
- **GIVEN** the rule `EURange` with `sh:targetSubjectsOf opcua:hasEURange`, and an entity whose attribute and whose attribute's sub-attribute each carry an `EURange` and are both out of range
- **WHEN** it is built and run in SQLite
- **THEN** both are solutions, and rdflib, evaluating the query with SHACL's focus nodes mapped to the entities holding them, answers the same

#### Scenario: Of an entity of any type
- **WHEN** an entity of a type that no shape names has an attribute with an `EURange` out of range
- **THEN** the rule fires for it

#### Scenario: A query that does not read the sub-attribute
- **GIVEN** the target `sh:targetSubjectsOf ex:range` and the query `?owner ?attribute $this . $this ngsild:hasValue ?v . FILTER(?v > 400)`
- **WHEN** attributes above 400 with and without `ex:range` exist at depths 1 and 2
- **THEN** only those that carry `ex:range` are solutions, as in rdflib with SHACL's focus nodes

#### Scenario: The holder read elsewhere
- **WHEN** a query says `?owner ?attribute $this . ?owner ex:a [ ngsild:hasValue ?x ]`
- **THEN** the build fails, naming `?owner` and the target

### Requirement: An attribute target is read in one form only
A shape with `sh:targetSubjectsOf` SHALL have no other target and no constraint but node-level `sh:sparql`. `$this` SHALL occur only in triple patterns of the query's top-level group, `?owner ?attribute $this` with variables only. Anything else SHALL be refused by name. `$this` inside a literal, an IRI or a comment SHALL be left as it is.

#### Scenario: Two targets
- **WHEN** a shape has `sh:targetSubjectsOf` and `sh:targetClass`
- **THEN** the build fails, naming both targets

#### Scenario: Another constraint of the shape
- **WHEN** a shape with `sh:targetSubjectsOf` also has an `sh:property` constraint
- **THEN** the build fails, naming the shape and the constraint, instead of compiling only its SPARQL

#### Scenario: A nested group
- **WHEN** `$this` occurs inside `OPTIONAL`, `MINUS`, `UNION`, `EXISTS`, `NOT EXISTS`, a sub-select, a `FILTER` or a `BIND`
- **THEN** the build fails, and the reason names the form

#### Scenario: Split patterns
- **WHEN** the triple patterns of `$this` are split by a `BIND`, an `OPTIONAL` or a `{ }` group between them
- **THEN** the build fails, and the reason asks to write them together; no reason names a variable of the compiler's own

#### Scenario: A constant name
- **WHEN** a query says `?owner ex:temperature $this`
- **THEN** the build fails, naming the constant

#### Scenario: `$this` in the message
- **WHEN** a query binds a text holding `"$this"`
- **THEN** the alert text holds `$this`, as in pySHACL

#### Scenario: An entity holding the sub-attribute itself
- **WHEN** the shapes or the knowledge show that `<s>` can also be an attribute of an entity (a node shape with a direct property shape on `sh:path <s>`, or an `rdfs:domain` of `<s>` in the knowledge)
- **THEN** the build fails, naming the shape, `<s>` and the reason, since pySHACL would take such an entity as a focus node

### Requirement: The alert of an attribute target is the entity's
The alert of a constraint with an attribute target SHALL be the entity's that holds the attribute, one per entity and shape, its text the messages of all its solutions. Only an entity holding an attribute that carries `<s>` SHALL have such an alert. The compiled constraint SHALL hold no list of target types.

#### Scenario: Two attributes of one entity
- **WHEN** an attribute and its sub-attribute of one entity are both out of their `EURange`
- **THEN** the entity has one alert whose text names both

#### Scenario: An entity without the sub-attribute
- **WHEN** an entity holds no attribute that carries `<s>`
- **THEN** it has no alert of the constraint, neither `ok` nor a violation

#### Scenario: No type condition
- **WHEN** the rule is built with knowledge that holds many classes
- **THEN** the compiled SQL holds no condition on the entities' types

### Requirement: Only the classic method compiles an attribute target
The classic method SHALL compile an attribute target. With the ladder method, a shape with an attribute target SHALL fall back to the classic method, named with the target (`shacl2flink/sparql-compilation`).

#### Scenario: The ladder method
- **WHEN** a shape with `sh:targetSubjectsOf` that the classic method compiles is built with the ladder method
- **THEN** the build succeeds, the shape is compiled by the classic method, and the build names the shape and its target

### Requirement: A deactivated SPARQL constraint or rule is not compiled
An `sh:sparql` constraint or an `sh:rule` rule that itself carries `sh:deactivated true` SHALL contribute no statement, with either method, while the other constraints and rules of its shape SHALL be compiled. A constraint or rule without `sh:deactivated`, or with `false`, SHALL be compiled as before.

#### Scenario: A deactivated constraint of an active shape
- **GIVEN** an active shape with two SPARQL constraints, of which one carries `sh:deactivated true` (as SemForge's Switch off writes it)
- **WHEN** a model that violates both is validated in SQLite and in the streaming job, with the classic and with the ladder method
- **THEN** the alert of the shape is the one of the active constraint, with its message and severity, as pySHACL reports it

#### Scenario: A deactivated rule of an active shape
- **WHEN** an `sh:rule` of an active shape carries `sh:deactivated true`
- **THEN** the rule constructs no attribute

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
