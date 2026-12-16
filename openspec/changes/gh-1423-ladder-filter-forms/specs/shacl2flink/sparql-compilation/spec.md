# Spec Delta

## ADDED Requirements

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
