# Spec Delta

## ADDED Requirements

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
