## RENAMED Requirements

- FROM: `### Requirement: Examples are a suite beside the model, never part of it`
- TO: `### Requirement: Test cases are a suite beside the model, never part of it`

## MODIFIED Requirements

### Requirement: Test cases are a suite beside the model, never part of it
A package MAY hold a suite of test cases in `tests/` at the root or in `model/tests/`. A package MAY instead hold it in `examples/` at the root or in `model/examples/`, the names of earlier packages, which stay readable. A package SHALL hold at most one suite: two of these directories make it invalid, and the report SHALL name both. The suite MAY be organised in arbitrary subdirectories. Documents of the suite SHALL NOT be part of the model-instance role.

#### Scenario: Grouped layout
- **WHEN** a package holds `model/model-instance.jsonld` and `model/tests/test_FilterShape/bad/without-cartridge.jsonld`
- **THEN** the model-instance role holds only the entities of `model/model-instance.jsonld`, and the suite holds the test case

#### Scenario: A package of an earlier release
- **WHEN** a package holds `examples/test_FilterShape/bad/without-cartridge.jsonld`
- **THEN** the suite holds the test case, and the package's digest is the one it had before

#### Scenario: Two suites
- **WHEN** a package holds both `tests/` and `examples/`
- **THEN** the package is invalid, and the report names `tests/` and `examples/` and says to keep one

### Requirement: The members of a package are defined
The members of a package SHALL be exactly: the descriptor; the local context file, when declared or present as `context.jsonld`; the documents of the three roles; the files of the suite of test cases, wherever the package holds it; the local NGSI-LD vocabulary file, when declared; the archives its components are vendored as; and `README.md` and `LICENSE` at the root, when present. No file or directory whose name begins with `.` SHALL be a member. Every other file, tracked by version control or not, SHALL NOT be a member.

#### Scenario: Derived file beside the roles
- **WHEN** the package root holds `model-instance.scorpio.jsonld` next to `model-instance.jsonld`
- **THEN** `model-instance.scorpio.jsonld` is not a member

#### Scenario: Tool state
- **WHEN** the package root holds `.semforge/cache/` and `.kms/releases.yaml`
- **THEN** nothing under `.semforge/` or `.kms/` is a member

#### Scenario: Vendored component
- **WHEN** the package declares the component `example` at `components/example-1.0.0.kms.zip`
- **THEN** `components/example-1.0.0.kms.zip` is a member, and the extracted component under `.semforge/` is not

#### Scenario: Test cases in tests/
- **WHEN** a package holds `tests/test_FilterShape/good/running.jsonld`
- **THEN** that file is a member and is in the package's archive
