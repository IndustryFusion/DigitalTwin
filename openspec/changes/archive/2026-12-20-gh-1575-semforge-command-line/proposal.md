Issue: #1575, #1577

## Why

SemForge's command line for 1.0 is smaller, as the maintainers decided on 2026-12-20 (#1564, #1574). The specifications should say what the command line does: four of them still describe commands that are gone. The same review renamed the place of a package's tests: `tests/`, whose members are test cases. Today it is `examples/`, which sounds like sample data rather than tests.

## What Changes

- **Test cases live in `tests/`.** A package holds its test cases in `tests/` or `model/tests/`. For 1.0, `examples/` and `model/examples/` are still read, so existing packages keep their digests. A package with two suites, in any combination, is invalid. `semforge new` writes `tests/`.
- **`semforge new` is the one way to create a package.** `init` is gone; `new` takes a name or an empty directory.
- **`semforge compact` assembles a package with components itself** instead of refusing it. The compacted form names the package with its components as its source.
- **`semforge check` reports every shape that shacl2flink cannot compile**, once per shape. The refusal of the former `semforge export` lives there now.
- **`semforge assemble` is a tool command.** A package without components is written again in the standard layout, as it is today.
- **The coverage threshold** is shown by `semforge test --coverage` and the editor's project view, marked when it is the default.
- **Removed from the specifications:** `semforge where`, `export`, `explain`, `observe` and `init`, wherever a requirement or a scenario names them. The code no longer has them.

## Out of Scope

- Renaming `examples/` in the existing packages (`kms/example`, the rule sets, the test corpora): their digests would change, and a published version would have to be raised.
- Dropping `examples/`: after 1.0, with a warning first.
- The word "example" in the requirements this change does not touch: there it means a test case. The requirements it touches say "test case".
- The editor's views beyond their texts.

## Impact

- **Contract change:** `contracts/kms-package`. The place of the test cases and the members of a package change. Readers: SemForge, and through SemForge the KMS deployer. shacl2flink does not read the suite.
- **Components:** SemForge SDK (command line, scaffold, package check, the VS Code extension's texts), documentation (`semantic-model/SemForge-SDK/docs`, READMEs, the design documents).
- **Specifications:** `contracts/kms-package`, `semforge-sdk/package-tools`, `semforge-sdk/sparql-deployable`, `semforge-sdk/package-compaction` and `semforge-sdk/components`.
