# Tasks

Unit tests run in `Build` (job `shacl2flink`): `pytest` with coverage, the SQL tests, and `test-layouts`, which runs the Makefile's targets on packages. The change adds an error of the build and no SQL, so nothing new runs on Flink; the K8s shards show that the e2e KMS still builds and deploys. New tests are written first and fail on `main`.

## 1. Tests first

- [x] 1.1 Scenario "A target that is not compiled" and "A SPARQL target alone": `sh:targetNode`, `sh:targetObjectsOf`, `sh:target` with a `sh:SPARQLTarget`, and an implicit class, each with a constraint and with a rule, built with both methods: status 1, the shape and the target in the output. Verified: fails on `main` (status 0).
- [x] 1.2 Scenarios "One of two targets" (`sh:targetNode` and `sh:target` beside `sh:targetClass`), "Reached through another shape" (`sh:node`, `sh:and`, `sh:not`) "Inside a property shape" and "A form that is not read" (no `sh:message`, no `sh:select`, `sh:TripleRule`, no type), with both methods. Verified: fails on `main`.
- [x] 1.3 Scenario "Several at once": one build names two that are left out and one query that cannot be compiled. Verified: fails on `main`.
- [x] 1.4 Scenarios "Without effect" and "A rule of a shape that only another one applies": a deactivated constraint, rule and shape, and an unreferenced shape without a target build and are not named. Verified: passes on `main` too; it guards against false alarms.
- [x] 1.5 Every package, fixture and rule set with SPARQL in the repository holds nothing that is left out. Verified: a test over the files, with the number of constraints and rules it saw, so that it cannot pass on nothing.
- [x] 1.6 Scenario "Checked without a build": `check_queries.py` names the same as the build, also as JSON. Verified: fails on `main`.
- [x] 1.7 The two corrected scenarios: a sub-attribute and `sh:targetSubjectsOf` with the ladder fall back to classic and are named. Verified by `tests/test_sparql_ladder_fallback.py` (passes on `main`: the behaviour is #1407's).

## 2. shacl2flink

- [x] 2.1 The function of D1 and D3, with the reasons. Verified by 1.1-1.5.
- [x] 2.2 `create_sql_checks_from_shacl.py` adds its findings to the errors of the build (D4). Verified by 1.1-1.3.
- [x] 2.3 `lib/query_check.py` uses it (D5). SemForge reads the same result (`semforge/target/deploy.py`) and shows a finding that has no query. Verified by 1.6 and a unit test in SemForge-SDK.
- [x] 2.4 The generated files of `kms/example` and `tests/e2e-kms` are byte-identical to `main`, with both methods. Verified locally, the result in the Pull Request.

## 3. Documentation

- [x] 3.1 `docs/supported-features.md`: the targets and forms that are read, the row `sh:targetNode`, and the sentence that the ladder refuses sub-attributes; `README.md`: the sentence on the plan check, "the ladder without the shapes it refuses". Verified by review.
