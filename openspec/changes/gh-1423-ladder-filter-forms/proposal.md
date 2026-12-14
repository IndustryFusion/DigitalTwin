# Proposal

Issue: #1423

## Why

`SPARQL_ENGINE=ladder` (alpha) refuses two forms that `classic` compiles, and since #1401 every shape with one of them runs on `classic`:

- a pattern made of FILTERs only, such as `FILTER NOT EXISTS { $this ex:speed [ ngsild:hasValue ?v ] }`, the usual way to say that an attribute is missing ("a FILTER without a triple");
- an end of `rdfs:subClassOf*` that only a FILTER sets, `?kind rdfs:subClassOf* ?super . FILTER(?super = e:E2ENotAClass)` ("rdfs:subClassOf* with an end that no other pattern binds").

Compiling them moves 4 queries of the semantics suite (111 to 115 of 154) and 1 shape of the e2e KMS (`E2EQuerySubclassStarShape`, 11 to 12 of 15 queries) onto the ladder. That's a step towards the release target of about 80 % (#1399).

## What Changes

- **FILTERs only.** A group without a triple pattern starts from the instances of the target class, as a group that starts with `OPTIONAL` already does. Its FILTERs, `NOT EXISTS` included, apply to them.
- **A `rdfs:subClassOf*` end set by a FILTER.** When a FILTER of a group says `?v = <IRI>`, and nothing in that group binds `?v` but an end of `rdfs:subClassOf*`, the end is that IRI. This holds inside `NOT EXISTS` too.
- The semantics suite's list of refused queries shrinks by these four, and the README's figures follow.

Both are changes to how the ladder plans a query. No new value kind, operator or join kind is added, so the Flink functions (`FlinkSqlGateway/sparql-udf`) and the shared vectors do not change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-compilation`: new requirement "The ladder compiles FILTER-only patterns and a subclass end set by a FILTER".

## Impact

- Component: `semantic-model/shacl2flink` (`lib/sparql_ladder.py`, the semantics and fallback tests, `README.md`).
- No contract between components changes, and the deployed SQL does not change. Only the `rdf` rows of the shapes that move from the classic fallback to the ladder change.
- Dependencies: none.

## Out of Scope

- `FILTER EXISTS` (the semi join, G8) and `FILTER NOT EXISTS` with a variable predicate (#1182): these keep falling back.
- A FILTER that sets a variable to a literal or to another variable. Only an IRI fixes a class.
- Casts to `xsd:double`/`xsd:decimal` (G5) and constant messages (#1318). Each needs its own change, and G5 needs the Java functions.
