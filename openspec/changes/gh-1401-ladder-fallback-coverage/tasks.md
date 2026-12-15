# Tasks

Unit tests run in `Build` (job `shacl2flink`): `pytest` over `semantic-model/shacl2flink/tests/` with coverage, plus the SQL tests. The Flink plan of the e2e KMS runs in the `flink-plan` job of `Build` (`make test-flink-plan`, both engines). End to end, the K8s shard `flink-ladder` builds and deploys `tests/e2e-kms` with `SPARQL_ENGINE=ladder` and runs the validation suites; it runs when a pull request changes the ladder's files, so this change runs it. Every new test is written first and fails on `main`.

## 1. Tests first

- [x] 1.1 Scenario "A variable predicate": a KMS with two shapes, one with `$this ?a [ ngsild:hasValue ?v ] FILTER(?a IN (...))`, built with the ladder in SQLite: the build succeeds, names the shape and `the predicate`, the other shape is ladder rows; the alerts equal those of the classic build. Verified: fails on `main` (the build stops), passes after 2.x.
- [x] 1.2 Scenario "Two refused shapes": two shapes refused for different reasons (variable predicate, `FILTER` inside `OPTIONAL`); the build output names both with their reasons. Verified: fails on `main` (one refusal shown).
- [x] 1.3 Scenario "One refused query of a shape": a shape with two `sh:sparql`, one refused; both are classic statements, no ladder rows for the shape, one alert as with classic. Verified: fails on `main`.
- [x] 1.4 Scenarios "Refused by both methods" (`UNION`) and "A BIND of what the group does not bind": the build exits non-zero and names the shape and `UNION` / the `BIND`; all classic problems listed at once. Verified: the `UNION` test fails on `main` (the message is the ladder's, not classic's list); the `BIND` test is a regression guard that passes on `main` and after.
- [x] 1.5 Scenario "Asked for, nothing refused": for `kms/example` and every SQL fixture in `tests/test_sparql_ladder_parity.py` `CASES` the ladder refuses nothing, classic's SPARQL translations are not called, and the build's statements, tables, views and Postgres rows are exactly those of the ladder translation plus the property translation, as before. Verified: `test_nothing_refused_builds_as_before` (it also reads the new report, so it fails on `main` too); plus a one-time byte comparison of the generated files of `kms/example` and `tests/e2e-kms` without its fallback shapes against `main`, whose result goes into the Pull Request (golden files would go stale with every later ladder change).
- [x] 1.6 Scenarios "A build with fallbacks" / "A build without fallbacks": `output/sparql-coverage.json` and the stderr summary for a 4-shape KMS with one refusal (3 of 4 queries, 3 of 4 shapes, the shape and reason) and for `kms/example` (all, no shape); a classic build writes `"engine": "classic"`. Verified: fails on `main` (no file).
- [x] 1.7 The fallback shapes of `tests/e2e-kms`: exactly `E2EQueryAnyAttributeShape`, `E2EQueryListShape`, `E2EQuerySubclassStarShape`, `E2EEURangeShape`, each with its reason. Verified: fails on `main`.
- [x] 1.8 Scenario "The deploy names the fallbacks": the function `sparql_fallback` of `validation_job.sh`, which `deploy_validation.sh` calls after the fingerprint, sourced by `tests/test_sparql_ladder_fallback.py` with an `output/sparql-coverage.json` holding a fallback prints the shape and `classic`; with none, or with `classic`, it prints no fallback line. Verified: fails on `main`.
- [x] 1.9 The methods meet through a rule (review of #1402): a rule on classic (a fallback shape) writes an attribute that a constraint on the ladder reads, and a rule on the ladder writes one that a fallback constraint reads; with the written attributes fed back, the alerts equal those of a classic build in SQLite. The Pull Request says whether the e2e KMS holds such a pair. Verified: `test_the_methods_meet_through_a_rule`, fails on `main`.
- [x] 1.10 Scenarios "A shape without an IRI" and "A query neither method compiled" (review of #1407): a blank-node shape with a constraint, with a rule, and with both (either one refused) gives the alerts and attributes of a classic build, two such shapes are told apart, and their name is the same in two builds; with classic made to miss the refused shape, the build exits 1 and names it. Verified: `test_a_shape_without_a_name_falls_back_too`, `test_two_shapes_without_a_name_are_told_apart`, `test_a_refused_shape_classic_does_not_compile_stops_the_build`, which fail on the reviewed head bd6d8a1d.

## 2. Fallback

- [x] 2.1 `lib/sparql_ladder.py`: `constraint_rules`, `construct_rules` and `compile_rules` collect refusals per shape instead of raising, drop every rule of a refused shape, keep the rule numbering over all queries. The refusals are collected only when the build passes a `Coverage`; without it the ladder raises as before, so the semantics suite (`tests/test_sparql_ladder_semantics.py`, `LADDER_REFUSED`) and `tests/test_sparql_ladder.py` stay unchanged and pass. Verified by 1.1-1.3, 1.9 and those suites.
- [x] 2.2 `lib/shacl_sparql_to_sql.py`, `lib/shacl_construct_to_sql.py`: an optional set of shapes to compile. Verified by 1.1, 1.3 and the unchanged classic tests.
- [x] 2.3 `create_sql_checks_from_shacl.py`: compile the refused shapes with classic, merge statements, tables and views, list classic's problems with the other errors. Verified by 1.1-1.5.

## 3. Coverage report

- [x] 3.1 Write `output/sparql-coverage.json` and the stderr summary in every build (D4). Verified by 1.6, 1.7.
- [x] 3.2 `deploy_validation.sh` prints the fallback shapes before it deploys (D5). Verified by 1.8; on the K8s shard `flink-ladder` the deploy names the four fallback shapes, and the deployer's bats suite passes unchanged (`flink-deploy`), both in K8s e2e run 49342577078.
- [x] 3.3 `make ladder-coverage` and a step of the `shacl2flink` job that appends it to `$GITHUB_STEP_SUMMARY` (D6). Verified: the step summary of the `Build` run 49240277473 shows both tables. `make helm` leaves `sparql-coverage.json` out of the chart (`test_the_chart_holds_manifests_only`): helm took it for a manifest without a kind.

## 4. End to end

- [x] 4.1 Remove `tests/e2e-kms/without_shapes.py`, `tests/test_e2e_without_shapes.py`, `LADDER_REFUSED_E2E` and every use (Makefile, `tests/test_flink_plan.py`, `tests/test_horizon.py`, `tests/test_postgres_inserts.py`, `tests/test_sparql_ladder_joins.py`, the e2e and Scorpio e2e bats suites, the shard selector `.github/scripts/e2e-shards.sh` and its test, which now name `lib/sparql_coverage.py` as a file of the ladder). `tests/bats/test-shacl-flink-ladder` checks that every fallback shape is deployed as a classic statement. Verified: `grep -rn "LADDER_REFUSED_E2E\|without_shapes"` is empty; pytest passes.
- [x] 4.2 Scenario "On Flink": the `flink-plan` job plans the mixed ladder build of the whole e2e KMS; the K8s shard `flink-ladder` deploys it and the suites expect the alerts of the four fallback shapes. Verified: `flink-plan` of `Build` run 49240277473 and `e2e (flink-ladder)` of K8s e2e run 49240277590 are green, on the same code before the rebase onto main (range-diff unchanged).

## 5. Documentation

- [x] 5.1 `README.md`, "Compile SPARQL: classic or ladder": the fallback per shape, the report, the deploy line, the goal of 100 % of the queries with the release target counted in queries, and the current figures (semantics suite, e2e KMS). Verified by review.
