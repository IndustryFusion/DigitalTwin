# Tasks

Unit tests run in `Build` (job `shacl2flink`). The change adds an error of the build and no SQL, so nothing new runs on Flink. New tests are written first and fail on `main`.

## 1. Tests first

- [ ] 1.1 Scenarios "Applied by another shape with other nodes" and "A connective decides with it": `sh:node`, `sh:and`, `sh:or`, `sh:xone`, `sh:not` on a node shape, `sh:node` and `sh:qualifiedValueShape` in a property shape, with both methods: status 1, both shapes and the way in the output. Verified: fails on `main` (status 0).
- [ ] 1.2 Scenarios "The same class", "A subclass", "The class of the values" and "Through a shape in between": the build succeeds and names nothing. For "A subclass" with the relation once in the shapes only and once in the knowledge only, with both methods, and an entity of the subclass that violates the constraint raises the alert in the SQLite run. Verified: passes on `main`; it guards against false alarms.
- [ ] 1.3 Scenario "Several shapes apply it": one finding names both. Two shapes that apply each other come to an end. Verified: fails on `main`.
- [ ] 1.4 The advice of the message: with the second `sh:targetClass` the package of 1.1 builds for `sh:node` and `sh:and`, and an entity of that class that violates the constraint raises an alert in the SQLite run. Verified by the test.
- [ ] 1.5 The findings of 1.1 agree with pySHACL: for each form an entity whose result depends on the constraint. Verified by the test.

- [ ] 1.6 Scenario "A connective further up": `sh:not`, `sh:or` and `sh:xone` above `sh:node`, `sh:and` and a property. Verified: fails on `main`.

## 2. shacl2flink

- [ ] 2.1 D2 to D4 in `lib/sparql_nodes.py`. Verified by 1.1 to 1.3, and by the existing test over all packages, fixtures and rule sets, which finds nothing.
- [ ] 2.2 `check_queries.py` and `make check-queries` read the knowledge too and name the same as the build, also as JSON; SemForge hands the knowledge of the package to the check. Verified by a unit test for each.
- [ ] 2.3 The generated files of `kms/example` and `tests/e2e-kms` are byte-identical to `main`, with both methods. Verified locally, the result in the Pull Request.

## 3. Documentation

- [ ] 3.1 `docs/supported-features.md`: the case, what is covered, the second target and what it also checks. The text for the release notes is in the Pull Request. Verified by review.
