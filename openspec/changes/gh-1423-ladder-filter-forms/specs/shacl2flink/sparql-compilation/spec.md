# Spec Delta

## ADDED Requirements

### Requirement: The ladder compiles FILTER-only patterns and a subclass end set by a FILTER
With `ladder`, a group of a SPARQL constraint without a triple pattern SHALL have one solution per instance of the target class, to which its FILTERs apply. An end of `rdfs:subClassOf*` that only a `FILTER(?v = <IRI>)` of its group sets SHALL be compiled as that IRI. Both SHALL give the alerts which `classic` gives.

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

#### Scenario: Bound elsewhere too
- **GIVEN** a constraint in which `?super` is also bound by another triple pattern of the group
- **WHEN** it is built with `SPARQL_ENGINE=ladder`
- **THEN** the FILTER compares as before, and the alerts are those of `SPARQL_ENGINE=classic`
