# Spec Delta

## ADDED Requirements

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
