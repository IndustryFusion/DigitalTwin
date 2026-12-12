# Tasks

Unit tests run in `Build` (job `shacl2flink`): `pytest` over `semantic-model/shacl2flink/tests/` with coverage, plus the SQL tests. The Flink plan of the e2e KMS runs in the `flink-plan` job of `Build` (`make test-flink-plan`, both engines). End to end, the K8s shard `flink-ladder` builds and deploys `tests/e2e-kms` with `SPARQL_ENGINE=ladder` and runs the validation suites; it runs when a pull request changes the ladder's files, so this change runs it. Every new test is written first and fails on `main`.

## 1. Tests first

- [ ] 1.1 Scenario "A variable predicate": a KMS with two shapes, one with `$this ?a [ ngsild:hasValue ?v ] FILTER(?a IN (...))`, built with the ladder in SQLite: the build succeeds, names the shape and `the predicate`, the other shape is ladder rows; the alerts equal those of the classic build. Verified: fails on `main` (the build stops), passes after 2.x.
- [ ] 1.2 Scenario "Two refused shapes": two shapes refused for different reasons (variable predicate, `FILTER` inside `OPTIONAL`); the build output names both with their reasons. Verified: fails on `main` (one refusal shown).
- [ ] 1.3 Scenario "One refused query of a shape": a shape with two `sh:sparql`, one refused; both are classic statements, no ladder rows for the shape, one alert as with classic. Verified: fails on `main`.
- [ ] 1.4 Scenarios "Refused by both methods" (`UNION`) and "A BIND of what the group does not bind": the build exits non-zero and names the shape and `UNION` / the `BIND`; all classic problems listed at once. Verified: the `UNION` test fails on `main` (the message is the ladder's, not classic's list); the `BIND` test is a regression guard that passes on `main` and after.
- [ ] 1.5 Scenario "Asked for, nothing refused": for `kms/example` and every SQL fixture in `tests/test_sparql_ladder_parity.py` `CASES` the ladder refuses nothing, classic's SPARQL translations are not called, and the build's statements, tables, views and Postgres rows are exactly those of the ladder translation plus the property translation, as before. Verified: a structural test that passes on `main` and after (a regression guard, not one of the tests that must fail on `main`); plus a one-time byte comparison of the generated files of `kms/example` and `tests/e2e-kms` without its fallback shapes against `main`, whose result goes into the Pull Request (golden files would go stale with every later ladder change).
- [ ] 1.6 Scenarios "A build with fallbacks" / "A build without fallbacks": `output/sparql-coverage.json` and the stderr summary for a 4-shape KMS with one refusal (3 of 4 queries, 3 of 4 shapes, the shape and reason) and for `kms/example` (all, no shape); a classic build writes `"engine": "classic"`. Verified: fails on `main` (no file).
- [ ] 1.7 The fallback shapes of `tests/e2e-kms`: exactly `E2EQueryAnyAttributeShape`, `E2EQueryListShape`, `E2EQuerySubclassStarShape`, `E2EEURangeShape`, each with its reason. Verified: fails on `main`.
- [ ] 1.8 Scenario "The deploy names the fallbacks": bats test of `deploy_validation.sh` (dry run) with an `output/sparql-coverage.json` holding a fallback prints the shape and `classic`; with none, or with `classic`, it prints no fallback line. Verified: fails on `main`.

## 2. Fallback

- [ ] 2.1 `lib/sparql_ladder.py`: `constraint_rules`, `construct_rules` and `compile_rules` collect refusals per shape instead of raising, drop every rule of a refused shape, keep the rule numbering over all queries. Verified by 1.1-1.3 and the unchanged semantics suite (`tests/test_sparql_ladder_semantics.py`, `LADDER_REFUSED` adapted to read the refusal from the result instead of the exception) and `tests/test_sparql_ladder.py`.
- [ ] 2.2 `lib/shacl_sparql_to_sql.py`, `lib/shacl_construct_to_sql.py`: an optional set of shapes to compile. Verified by 1.1, 1.3 and the unchanged classic tests.
- [ ] 2.3 `create_sql_checks_from_shacl.py`: compile the refused shapes with classic, merge statements, tables and views, list classic's problems with the other errors. Verified by 1.1-1.5.

## 3. Coverage report

- [ ] 3.1 Write `output/sparql-coverage.json` and the stderr summary in every build (D4). Verified by 1.6, 1.7.
- [ ] 3.2 `deploy_validation.sh` prints the fallback shapes before it deploys (D5). Verified by 1.8 and the deployer's bats suite unchanged.
- [ ] 3.3 `make ladder-coverage` and a step of the `shacl2flink` job that appends it to `$GITHUB_STEP_SUMMARY` (D6). Verified: the step summary of the PR's `Build` run shows both tables (link in the PR).

## 4. End to end

- [ ] 4.1 Remove `tests/e2e-kms/without_shapes.py`, `tests/test_e2e_without_shapes.py`, `LADDER_REFUSED_E2E` and every use (Makefile, `tests/test_flink_plan.py`, `tests/test_horizon.py`, `tests/test_postgres_inserts.py`, `tests/test_sparql_ladder_joins.py`, the e2e and Scorpio e2e bats suites). Verified: `grep -rn "LADDER_REFUSED_E2E\|without_shapes"` is empty; pytest passes.
- [ ] 4.2 Scenario "On Flink": the `flink-plan` job plans the mixed ladder build of the whole e2e KMS; the K8s shard `flink-ladder` deploys it and the suites expect the alerts of the four fallback shapes. Verified: both green on the PR (run links in the PR).

## 5. Documentation

- [ ] 5.1 `README.md`, "Compile SPARQL: classic or ladder": the fallback per shape, the report, the deploy line, the goal of 100 % of the queries with the release target counted in queries, and the current figures (semantics suite, e2e KMS). Verified by review.
