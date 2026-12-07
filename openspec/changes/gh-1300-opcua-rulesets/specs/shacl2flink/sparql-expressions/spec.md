## ADDED Requirements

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
The classic method SHALL compile sub-attributes, the JSON payload and `ifn:jsonNumber` for SQLite and Flink. The ladder method SHALL compile each of them or refuse it by name.

#### Scenario: The ladder method
- **WHEN** a constraint reading a sub-attribute is built with the ladder method, and the ladder does not support the form
- **THEN** the build fails, and the reason names the sub-attribute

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
The classic method SHALL compile an attribute target; the ladder method SHALL refuse it by name.

#### Scenario: The ladder method
- **WHEN** a shape with `sh:targetSubjectsOf` is built with the ladder method
- **THEN** the build fails, and the reason names the target and the classic method

## MODIFIED Requirements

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
