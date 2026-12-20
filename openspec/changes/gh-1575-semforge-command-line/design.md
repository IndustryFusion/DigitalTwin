## Context

The maintainers' review of SemForge's command line (#1564) removed or merged ten commands: import, init, explain, resolve, observe, serve-context, retarget, where and export, and assemble became a tool command. #1566 and #1574 implemented this in the code and the help. Five specifications still name the old commands or rely on them. The same review named the test suite `tests/` and its members test cases.

## Decisions

**Both names for 1.0, one per package.** `tests/` (or `model/tests/`) is the name from now on. `examples/` and `model/examples/` stay readable, so no existing package changes its files or its digest, and no published version has to be raised. A package with two suites, also `tests/` and `examples/`, is invalid, as two suites are today. Alternatives: rename every package now, which changes digests and forces version bumps three weeks before the release; or keep `examples/`, which the maintainers rejected.

**"Test case" in what users read and in the requirements this change touches.** The help, glossary, concept page, guides and extension say "test case", and so do the requirements and scenarios this change modifies, the contract's included; the suite's requirement is renamed to "Test cases are a suite beside the model, never part of it" (a rename OpenSpec records as such). `expectations.yaml` keeps its name, and so do its keys. Requirements this change does not touch keep "example" for a test case, also in their names: renaming them would make each one a modification without a change of behaviour, or a removal and an addition. Alternative: rename the word in every spec now.

**compact assembles, records the source.** A package with components is assembled into a temporary directory and compacted from there. `compactedFrom` names the package with its components, the one the author tests and publishes, not the temporary assembled form. Alternative: keep the refusal; it made authors run a tool command for no reason.

**check owns the compile check.** The check that refused a package in `semforge export` reports in `semforge check`, with the profile's code, as an error. A SPARQL query that cannot be deployed is reported once, as `not-deployable`, not a second time with its code.

**assemble on a package without components.** The current spec says it is refused; the code writes it again in the standard layout, and shacl2flink and the README rely on that. The MODIFIED requirement records the behaviour as it is.

**The threshold is shown where a user looks.** `semforge where` showed the default threshold; it is gone. `semforge test --coverage` prints the threshold already and now marks the default.

## Risks

- A tool outside this repository that reads `examples/` directly would not see `tests/`. Within the repository, only SemForge reads the suite.
- Packages created by SemForge 1.0 cannot be read by an older SemForge. Older SemForges are not supported.

## Conflicts with component documentation

The design documents (`manifest.md`, `architecture.md`, `implementation-plan.md`) describe the removed commands; they are updated in this change. The READMEs and guides were updated with #1566 and #1574, and say `tests/` with the implementation.
