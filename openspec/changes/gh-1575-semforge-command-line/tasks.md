Every task names its test. The getting-started guide, run as written by a unit test and once more with SemForge installed by uv, is the end-to-end test.

## 1. Test cases in tests/

- [x] 1.1 The package check reads the suite in `tests/`, `model/tests/`, `examples/` or `model/examples/`, refuses two suites, and counts the suite's files as members. Verified: unit tests for each of the four places, and for `tests/` with `examples/`; the digest of a package with `examples/` is unchanged.
- [x] 1.2 The test runner, the editor and every command that finds the cases use the same rule. Verified: `semforge test` on a package with `tests/` and on one with `examples/`; the extension's unit and e2e tests.
- [x] 1.3 `semforge new` writes `tests/` (grouped: `model/tests/`). Verified: the scaffold tests; the getting-started guide.
- [x] 1.4 The help, glossary, concept page, guides, READMEs and the extension's texts say "test case" and `tests/`; the concept section is "Model and test cases", and the help's See lines name it. Verified: the reference, glossary and link tests.

## 2. The command line in the specs

- [x] 2.1 `semforge test --coverage` marks the default threshold. Verified: a unit test on a package without `tests.coverage`.
- [x] 2.2 `semforge check` reports a SPARQL query that cannot be deployed once. Verified: a unit test counts the rows.
- [x] 2.3 `compact`, `assemble` and `new` behave as the deltas say. Verified: the existing tests of #1574, checked against every scenario.
- [ ] 2.4 No main spec names a removed command after the sync. Verified: a check in the SemForge unit tests that reads `openspec/specs`. Goes with the archive, which syncs the main specs.
- [x] 2.5 The design documents describe the command line as it is. Verified by reading.
