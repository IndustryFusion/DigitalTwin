# Tasks

Unit tests run in `Build` (job `shacl2flink`): `pytest` over `semantic-model/shacl2flink/tests/` with coverage. `tests/test_sparql_ladder_semantics.py` runs every query of `tests/test_sparql_semantics.py` through both methods, compares the ladder with classic and SPARQL, and names every refusal (`LADDER_REFUSED`). End to end, the K8s shard `flink-ladder` deploys the whole e2e KMS with `SPARQL_ENGINE=ladder`; it runs for every change of `lib/sparql_ladder.py`. New tests are written first and fail on `main`.

## 1. Tests first

- [x] 1.1 Scenario "An attribute is missing": the queries `not exists`, `a named instance in not exists` and `not a target that does not exist` leave `LADDER_REFUSED`. Verified: the semantics suite fails on `main` ("refused unexpectedly"), and passes after 2.1 with `ladder == classic` and the SPARQL answer.
- [x] 1.2 Scenario "A subclass end set by a FILTER": `FILTER_FORMS` of `tests/test_sparql_ladder_semantics.py`, compared with classic and SPARQL like the suite but not counted in its coverage, so that the figure stays comparable; plus the e2e KMS's `E2EQuerySubclassStarShape`, which leaves the e2e fallback list (`E2E_FALLBACK` of `tests/test_sparql_ladder_fallback.py`). Verified: fails on `main`.
- [x] 1.3 Scenario "Inside NOT EXISTS": `not reaching by a variable, inside not exists` leaves `LADDER_REFUSED`. Verified as 1.1.
- [x] 1.4 Scenario "Bound elsewhere too": a query in which `?c` is also bound by `?c ex:label ?l`, with a FILTER on it; the ladder compiles it and equals classic. The same where the pattern around a `NOT EXISTS` binds it, and where two `NOT EXISTS` give one name two IRIs. An end that only an `OPTIONAL` binds is refused. Verified: `FILTER_FORMS` and `test_what_cannot_be_compiled_fails_and_names_the_shape`.
- [x] 1.5 `FILTER EXISTS` alone and `not exists any` still fall back, with their real reasons (`the expression Builtin_EXISTS`, `the predicate`). Verified by `LADDER_REFUSED`.
- [x] 1.6 Scenario "An attribute as the focus node" (review of #1424): a FILTER-only constraint of a shape with `sh:targetSubjectsOf` stops the build and is named. Verified: `test_filters_only_of_an_attribute_target_stop_the_build`.

## 2. Ladder

- [x] 2.1 `lib/sparql_ladder.py`: `Query.filter` seeds a group without a triple with the leaf of the target's instances. Verified by 1.1, 1.3.
- [x] 2.2 `lib/sparql_ladder.py`: the pins of D2 (collect, check, share with nested groups, pinned star ends, the variable resolves to the IRI). Verified by 1.2-1.4.

## 3. End to end and documentation

- [x] 3.1 The K8s shard `flink-ladder` with `E2EQuerySubclassStarShape` on the ladder: its alerts are those the suites expect. Verified: `e2e (flink-ladder)` of K8s e2e run 49690668812 is green on the merged commit 0f72fc10.
- [x] 3.2 `README.md`: the list of forms the ladder refuses, and the coverage figures (semantics suite, e2e KMS), which `tests/test_ladder_coverage.py` checks. Verified by that test and review.
