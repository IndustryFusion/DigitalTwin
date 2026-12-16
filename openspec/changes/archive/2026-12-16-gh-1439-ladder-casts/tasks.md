# Tasks

Unit tests run in `Build`: job `shacl2flink` (`pytest` with coverage; `tests/test_sparql_ladder_semantics.py` compares every compiled query with classic and SPARQL), and the gateway's Java tests (`VectorsTest.java` over the shared vectors, run when its image is built). End to end, the K8s shard `flink-ladder` deploys the e2e KMS with `SPARQL_ENGINE=ladder` on a gateway image built from the branch. New tests are written first and fail on `main`.

## 1. Tests first

- [x] 1.1 Scenarios "A cast in a comparison" and "A decimal cast against a variable": `cast`, `cast against a variable` and `decimal cast` leave `LADDER_REFUSED`, checked against classic and SPARQL; two new queries, `a cast of a text that is no number` and its decimal twin, pin that a text which is no number casts to nothing in SPARQL, classic (which reads it with `SQL_DIALECT_NUMBER` already, NULL in SQLite and Flink) and the ladder (review of #1450). Verified: fails on `main` ("refused unexpectedly").
- [x] 1.2 Scenarios "Not a number" and "The text of a cast": shared vectors for `double` (a number, a numeric text, a non-number, a comparison, `STR`), run by the Python tests and `VectorsTest.java`. Verified: fail on `main` (unknown operator).

## 2. Ladder and gateway

- [x] 2.1 `lib/sparql_ladder.py`: `CASTS` maps `xsd:double` and `xsd:decimal` to `double`, and `evaluate` computes it. Verified by 1.1, 1.2.
- [x] 2.2 `FlinkSqlGateway/sparql-udf`: `double` in `Expression.java`. Verified by 1.2 (`VectorsTest.java`).

## 3. End to end and documentation

- [x] 3.1 The `flink-ladder` shard on the branch's gateway image stays green. Verified: `e2e (flink-ladder)` of K8s e2e run 49343032638 (and `Build` run 49343032785) are green, on the same code before the rebase.
- [x] 3.2 `README.md`: the casts leave the list of refused forms, and the coverage figures follow: 127 of 163 queries of the semantics suite (the two new queries raise the total). Verified by `tests/test_ladder_coverage.py` and review.
