# Tasks

Unit tests run in `Build`: job `shacl2flink` (`pytest` with coverage; `tests/test_sparql_ladder_semantics.py` compares every compiled query with classic and SPARQL), job `flink-plan` (Flink plans the e2e KMS with both engines) and the gateway's Java tests (`VectorsTest.java` over `tests/sparql-ladder-vectors.json`). End to end, the K8s shard `flink-ladder` deploys the e2e KMS with `SPARQL_ENGINE=ladder` on a gateway image built from the branch. New tests are written first and fail on `main`.

## 1. Tests first

- [ ] 1.1 Scenarios "The condition reads the outer pattern", "A match that fails the condition", "An optional inside an optional": the five queries leave `LADDER_REFUSED`, and the semantics suite checks `ladder == classic` and the SPARQL answer. Verified: fails on `main` ("refused unexpectedly"), passes after 2.x.
- [ ] 1.2 Scenario "An error in the condition": vectors for `sparql_match` (holds, fails, error, no `on`, NULL right side) in `tests/sparql-ladder-vectors.json`, run by the Python tests and `VectorsTest.java`. Verified: fail on `main` (unknown function).
- [ ] 1.3 Scenario "The job keeps its joins": a test that adds a query with a `FILTER` inside `OPTIONAL` to a KMS and compares the join count (`sparql_ladder_sql.joins`) and the generated SQL. Verified: fails on `main` (refused).
- [ ] 1.4 An e2e shape with a `FILTER` inside `OPTIONAL` in `tests/e2e-kms` and its cases in the e2e suites, so the K8s shards run it on both engines. Verified: the classic shard expects its alerts on `main`; the ladder shard compiles it only after 2.x.

## 2. Ladder and gateway

- [ ] 2.1 `lib/sparql_ladder.py`: the `on` conditions of a left join (D3), the step's `on` in the path, `udf_match`, `register_sqlite`. Verified by 1.1-1.3.
- [ ] 2.2 `lib/sparql_ladder_sql.py`: the `ON` term of every level. Verified by 1.1, 1.3 and the unchanged SQL tests of the other queries.
- [ ] 2.3 `FlinkSqlGateway/sparql-udf`: `sparql_match`, non-deterministic, registered with the other functions. Verified by 1.2 (`VectorsTest.java`) and `flink-plan`.

## 3. End to end and documentation

- [ ] 3.1 `flink-plan` plans the ladder build of the e2e KMS, and the K8s shard `flink-ladder` raises the alerts of 1.4 on the branch's gateway image. Verified: green on the PR (run links).
- [ ] 3.2 `README.md`: the list of refused forms, the coverage figures (checked by `tests/test_ladder_coverage.py`), and that a ladder build needs the gateway of its release. Verified by that test and review.
