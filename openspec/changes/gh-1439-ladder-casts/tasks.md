# Tasks

Unit tests run in `Build`: job `shacl2flink` (`pytest` with coverage; `tests/test_sparql_ladder_semantics.py` compares every compiled query with classic and SPARQL), and the gateway's Java tests (`VectorsTest.java` over the shared vectors, run when its image is built). End to end, the K8s shard `flink-ladder` deploys the e2e KMS with `SPARQL_ENGINE=ladder` on a gateway image built from the branch. New tests are written first and fail on `main`.

## 1. Tests first

- [ ] 1.1 Scenarios "A cast in a comparison" and "A decimal cast against a variable": `cast`, `cast against a variable` and `decimal cast` leave `LADDER_REFUSED`, checked against classic and SPARQL. Verified: fails on `main` ("refused unexpectedly").
- [ ] 1.2 Scenarios "Not a number" and "The text of a cast": shared vectors for `double` (a number, a numeric text, a non-number, a comparison, `STR`), run by the Python tests and `VectorsTest.java`. Verified: fail on `main` (unknown operator).

## 2. Ladder and gateway

- [ ] 2.1 `lib/sparql_ladder.py`: `CASTS` maps `xsd:double` and `xsd:decimal` to `double`, and `evaluate` computes it. Verified by 1.1, 1.2.
- [ ] 2.2 `FlinkSqlGateway/sparql-udf`: `double` in `Expression.java`. Verified by 1.2 (`VectorsTest.java`).

## 3. End to end and documentation

- [ ] 3.1 The `flink-ladder` shard on the branch's gateway image stays green. Verified: run link in the PR.
- [ ] 3.2 `README.md`: the casts leave the list of refused forms, and the coverage figures follow. Verified by `tests/test_ladder_coverage.py` (with #1407) and review.
