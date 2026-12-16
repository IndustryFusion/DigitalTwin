# Proposal

Issue: #1401

## Why

`SPARQL_ENGINE=ladder` (alpha) is all or nothing today. The first SPARQL query it refuses stops the build, and the requirement "The ladder fails loud" of `shacl2flink/sparql-compilation` forbids compiling that query with `classic`. So a KMS with a single unsupported query cannot use the ladder at all, a build shows one refusal at a time, and the e2e test deletes the four refused shapes of `tests/e2e-kms` before its ladder run (`tests/e2e-kms/without_shapes.py`, `LADDER_REFUSED_E2E`), so the ladder shard never tests them. Nobody can see how much of a KMS the ladder compiles: the 1.0 baseline in #1399 (111 of 154 queries of the semantics suite, 72 %; 11 of 15 queries of the e2e KMS) was counted by hand.

For 1.0, `classic` stays the default and the fallback, and the ladder's share is measured and reported (#1399, "SPARQL ladder: alpha, with coverage").

## What Changes

- **Per-shape fallback.** With `SPARQL_ENGINE=ladder` the ladder compiles what it supports and collects every refusal instead of stopping at the first. A shape with a refused query is compiled by `classic`, all its SPARQL constraints and rules, in the same build, because the constraints of one shape share one alert. A query that `classic` refuses too still fails the build, and all such problems are listed at once, as with `classic` today.
- **Coverage report.** Every ladder build prints how many SPARQL queries and how many shapes the ladder compiled out of all, and names each shape that falls back with the reason, and writes the same into `output/sparql-coverage.json`. The release target counts queries, to stay comparable with the 1.0 baseline; shapes are reported beside them.
- **Visible at deploy.** The deploy of a validation (`make flink-deploy`, and so the KMS deployer's Job log) prints the shapes that run on `classic`, also for a prepared build that is deployed without a build.
- **CI reports it.** The `Build` job prints the coverage of the semantics suite and of the e2e KMS into its step summary. The README states the goal (100 %) and the current figures.
- **The e2e deploys the whole e2e KMS** with the ladder: `without_shapes.py`, its test and `LADDER_REFUSED_E2E` go away. The suites expect the alerts of the four shapes in the ladder shard too, from their `classic` statements.
- A build in which the ladder refuses nothing generates exactly the SQL it generates today.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-compilation`: "The ladder fails loud" is replaced by a fallback per shape with a report; "Two methods, classic by default" (scenario "Asked for") allows the statements of the fallback shapes; new requirement "The ladder's coverage is reported".

## Impact

- Component: `semantic-model/shacl2flink` (`create_sql_checks_from_shacl.py`, `lib/sparql_ladder.py`, `lib/sparql_ladder_sql.py`, `lib/shacl_sparql_to_sql.py`, `lib/shacl_construct_to_sql.py`, `deploy_validation.sh`, `Makefile`, the e2e suites, `README.md`) and `.github/workflows/build.yaml` (step summary).
- No contract between components changes. A mixed build deploys the ladder's statements and `classic` statements of the fallback shapes into the one validation job, both kinds already deployed today. The KMS deployer's result (`contracts/kms-deployer`) is unchanged; the fallback appears in its Job log.
- The ladder's join count (`output/sparql-ladder-joins.txt`) and its check against the running plan count the ladder's joins only, as they do today.
- Dependencies: none.

## Out of Scope

- Closing any gap of the ladder (G1-G19 of the parity inventory): #1182, WP3-WP6, #1318 follow separately.
- A strict mode that keeps today's fail-loud build. The semantics suite pins the refusals by name and a test pins the fallback shapes of the e2e KMS, so a regression fails CI without it.
- A minimum coverage that fails the build.
- Making `ladder` the default.
