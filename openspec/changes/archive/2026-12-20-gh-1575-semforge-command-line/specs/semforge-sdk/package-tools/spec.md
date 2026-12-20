## MODIFIED Requirements

### Requirement: The coverage threshold is a package setting
`tests.coverage` SHALL be shown with the other package settings, together with the default of 80 when it is not declared, and SHALL be editable where the other settings are.

#### Scenario: Default threshold shown
- **WHEN** a package does not declare `tests.coverage`
- **THEN** `semforge test --coverage` and the editor's project view show the threshold as 80, marked as the default

### Requirement: Commands accept an archive
Every command that reads a package (`validate`, `test`, `check`, `diff`) SHALL also accept the path of an archive. The archive SHALL be verified before it is read, and the command SHALL give the same results as on the directory it was packed from. Commands that change a package SHALL refuse an archive and say that it is read-only.

#### Scenario: Validate an archive
- **WHEN** `semforge validate example-1.0.0.kms.zip` is run
- **THEN** it reports the same violations and exit code as `semforge validate semantic-model/kms/example`

#### Scenario: Edit an archive
- **WHEN** a command that writes to the package is given an archive
- **THEN** it changes nothing and reports that a packed package is read-only

### Requirement: New packages conform
`semforge new` SHALL create a package that passes `semforge verify`: a `kms.yaml` declaring `name`, `version: 0.1.0` and `format: 1`, the model-instance role named `model-instance.jsonld`, its test cases in `tests/` (in `model/tests/` when the model is grouped under `model/`), and a local NGSI-LD vocabulary copied into the package rather than referred to outside it. The package SHALL pass `semforge check` without errors and `semforge test` without findings about NGSI-LD terms, without network access. `semforge new` SHALL take a name, which becomes a new directory, or a directory, which SHALL be empty if it exists.

#### Scenario: Fresh package verifies
- **WHEN** `semforge new demo` is run and then `semforge verify demo`
- **THEN** verification succeeds, and the test cases are in `demo/model/tests/`

#### Scenario: Fresh package passes its checks offline
- **WHEN** `semforge new demo` is run on a machine without network access and without `SEMFORGE_NGSILD`, and then `semforge check demo` and `semforge test demo`
- **THEN** `check` reports no error, `test` reports no NGSI-LD term as undeclared, and nothing is fetched

#### Scenario: A directory that is not empty
- **WHEN** `semforge new plant` is run where `plant/` holds a file
- **THEN** nothing is written, and the report says that `plant` is not empty

### Requirement: The SDK ships the NGSI-LD core context
The SDK SHALL ship, byte for byte and checked by its hash on every read, the NGSI-LD core context that the packages it creates name, together with the copyright and licence under which ETSI publishes it, so that a package's tests need no network to resolve it.

#### Scenario: A new package offline
- **WHEN** a package created by `semforge new` is verified with `--tests` on a machine without network access
- **THEN** its context, which names the NGSI-LD core context, resolves, and the tests run

#### Scenario: A changed copy
- **WHEN** the shipped copy of the core context differs from the hash the SDK pins
- **THEN** the tests do not run, and the report names the copy

## ADDED Requirements

### Requirement: check reports the shapes the platform cannot compile
`semforge check` SHALL report, as an error with the code of the target profile, every shape that shacl2flink's profile cannot express, with the file and line of the shape, and exit 1. Such a shape would never be validated on the platform.

#### Scenario: A constraint outside the profile
- **WHEN** `semforge check` is run on a package with a shape that shacl2flink's profile cannot express
- **THEN** it lists that shape with the profile's code at its file and line, and exits 1
