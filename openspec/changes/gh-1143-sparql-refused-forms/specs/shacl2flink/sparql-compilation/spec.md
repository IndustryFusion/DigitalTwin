## MODIFIED Requirements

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

### Requirement: The ladder fails loud
A query `ladder` does not support SHALL stop the build with a message naming the shape, what is not supported, and that `classic` can be used instead. It SHALL NOT be skipped or compiled with the other method.

#### Scenario: Unsupported query
- **WHEN** a KMS with a `UNION` in a SPARQL constraint is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status, and the message names the shape and `UNION`

#### Scenario: A BIND of what the group does not bind
- **WHEN** a KMS with a SPARQL constraint whose `OPTIONAL` holds a `BIND` naming a variable that the `OPTIONAL` does not bind, `BIND(?p AS ?q)` with `?p` an entity or `BIND(?l AS ?k)` with `?l` a value, is built with `SPARQL_ENGINE=ladder`
- **THEN** the build exits with a non-zero status, and the message names the shape and the `BIND`
