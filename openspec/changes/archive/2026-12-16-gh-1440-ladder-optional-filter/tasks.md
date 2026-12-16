# Tasks

Unit tests run in `Build`: job `shacl2flink` (`pytest` with coverage; `tests/test_sparql_ladder_semantics.py` compares every compiled query with classic and SPARQL), job `flink-plan` (Flink plans the e2e KMS with both engines) and the gateway's Java tests (`VectorsTest.java` over `tests/sparql-ladder-vectors.json`). End to end, the K8s shard `flink-ladder` deploys the e2e KMS with `SPARQL_ENGINE=ladder` on a gateway image built from the branch. New tests are written first and fail on `main`.

## 1. Tests first

- [x] 1.1 Scenarios "The condition reads the outer pattern", "A match that fails the condition", "An optional inside an optional": the five queries leave `LADDER_REFUSED`, and the semantics suite checks `ladder == classic` and the SPARQL answer. Verified: fails on `main` ("refused unexpectedly"), passes after 2.x.
- [x] 1.2 Scenario "An error in the condition": vectors for `sparql_match` (holds, fails, error, no `on`, NULL right side) in `tests/sparql-ladder-vectors.json`, run by the Python tests and `VectorsTest.java`. Verified: fail on `main` (unknown function).
- [x] 1.3 Scenario "The job keeps its joins": a test that adds a query with a `FILTER` inside `OPTIONAL` to a KMS and compares the join count (`sparql_ladder_sql.joins`) and the generated SQL. Verified: fails on `main` (refused).
- [x] 1.4 An e2e shape with a `FILTER` inside `OPTIONAL` in `tests/e2e-kms` and its cases in the e2e suites, so the K8s shards run it on both engines (`E2EQueryOptionalFilterShape`, the cases `ten` and `hundred` of the Scorpio e2e suite). Verified: the classic shard expects its alerts on `main`; the ladder shard compiles it only after 2.x.

## 2. Ladder and gateway

- [x] 2.1 `lib/sparql_ladder.py`: the `on` conditions of a left join (D3), the step's `on` in the path, `udf_match`, `register_sqlite`. Verified by 1.1-1.3.
- [x] 2.2 `lib/sparql_ladder_sql.py`: the `ON` term, only on the levels where a rule has the condition of an OPTIONAL's FILTER (the review of #1442: a ladder without one is as before, no call of `sparql_match`). Verified by 1.1, 1.3 and the unchanged SQL tests of the other queries. Measured (Java, 10^6 pairs after warm-up): about 0.33 µs per matched pair with a condition, about 5 ns without, in the same range as `sparql_step`, which parses the path per row too.
- [x] 2.3 `FlinkSqlGateway/sparql-udf`: `sparql_match`, non-deterministic, registered with the other functions. Verified by 1.2 (`VectorsTest.java`) and `flink-plan`.

## 3. End to end and documentation

- [x] 3.1 `flink-plan` plans the ladder build of the e2e KMS, and the K8s shard `flink-ladder` raises the alerts of 1.4 on the branch's gateway image. Verified: `flink-plan` of `Build` run 49343017825 and `e2e (flink-ladder)` of K8s e2e run 49343017816 are green, on the same code before the rebase onto #1407.
- [x] 3.2 `README.md`: the list of refused forms and that a ladder build needs the gateway of its release , and the coverage figures (checked by `tests/test_ladder_coverage.py`): 122 of 161 queries of the semantics suite, 12 of 16 of the e2e KMS. Verified by that test and review.
