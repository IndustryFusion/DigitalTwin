# semforge-sdk/package-tools Specification

## Purpose
Defines how the SemForge SDK, which authors and manages KMS packages, creates
packages that conform to the KMS package contract, packs and verifies them,
tests and publishes them, versions them, warns when a published package is
changed, and works on a packed package.

## Requirements

### Requirement: Pack a package
The SDK SHALL provide `semforge pack [PATH] [--output FILE]`. It SHALL resolve the package that applies at `PATH`, check that it is a valid KMS package, and write its archive to `FILE` or to `<name>-<version>.kms.zip` in the current directory. It SHALL print the archive path and the package digest, and list every file under the root it left out because it is not a member.

#### Scenario: Packing the example package
- **WHEN** `semforge pack semantic-model/kms/default` is run
- **THEN** `example-<version>.kms.zip` is written, the digest is printed, `model-instance.scorpio.jsonld` is listed as left out, and the exit code is 0

### Requirement: Packing refuses what it cannot vouch for
`semforge pack` SHALL write nothing and exit with code 2 when the package is not valid, or when its version is published with a different digest.

#### Scenario: Packing an invalid package
- **WHEN** `semforge pack` is run on a package whose descriptor has no `version`
- **THEN** no archive is written, the missing `version` is reported and the exit code is 2

#### Scenario: Packing a changed published version
- **WHEN** `semforge pack` is run on a package whose published version `1.0.0` has since changed
- **THEN** no archive is written and the report says that version `1.0.0` must be raised

### Requirement: Verify a package in either form
The SDK SHALL provide `semforge verify TARGET`, where `TARGET` is a package directory or an archive. It SHALL apply the checks of the KMS package contract, print the name, version and package digest on success and exit 0, and print each failure with the path it concerns and exit 2 otherwise. With `--format json` it SHALL print the same result as one JSON object.

#### Scenario: Directory and archive agree
- **WHEN** `semforge verify` is run on a package directory and on the archive packed from it
- **THEN** both succeed and print the same package digest

#### Scenario: Tampered archive
- **WHEN** `semforge verify` is run on an archive in which one member was modified
- **THEN** it exits 2 and names that member

### Requirement: Publish a version
The SDK SHALL provide `semforge publish [PATH] [--output FILE]`. It SHALL pack the package as `semforge pack` does and record its version, package digest and the date in `.kms/releases.yaml`. Publishing a version that is already recorded with the same digest SHALL change nothing and succeed; with a different digest it SHALL fail as packing does.

#### Scenario: First publication
- **WHEN** `semforge publish` is run on `example` at version `1.0.0`, which is not recorded
- **THEN** `example-1.0.0.kms.zip` is written and `.kms/releases.yaml` lists `1.0.0` with the printed digest

#### Scenario: Publishing again unchanged
- **WHEN** `semforge publish` is run again without any change
- **THEN** the record is unchanged and the archive is byte-identical to the first

### Requirement: Publishing runs the tests
`semforge publish` SHALL run every example of the suite and measure the coverage before it packs. When an example does not meet its expectations or the coverage is below the threshold, it SHALL write and record nothing, exit with code 2, and report the failing examples and the constraints that are not covered. Otherwise it SHALL record the test results with the version.

#### Scenario: Publishing an undertested package
- **WHEN** `semforge publish` is run on a package with a coverage of 5 % and no declared threshold
- **THEN** no archive is written, `.kms/releases.yaml` is unchanged, the report gives 5 % against 80 % with the uncovered constraints, and the exit code is 2

#### Scenario: Publishing a tested package
- **WHEN** `semforge publish` is run on a package whose examples all meet their expectations and whose coverage is 85 %
- **THEN** the archive is written and the release record lists the examples, 85 % and the threshold of 80 %

### Requirement: Verification can run the tests again
`semforge verify --tests TARGET` SHALL also run the tests of the package or archive, report the examples and the coverage, and fail when an example does not meet its expectations. It SHALL compare the result with a release record when one is available: a directory's own `.kms/releases.yaml`, or for an archive the record given with `--record FILE`. For a published version, a result that differs from its record SHALL fail.

#### Scenario: Re-running an archive against its record
- **WHEN** `semforge verify --tests example-1.0.0.kms.zip --record semantic-model/kms/example/.kms/releases.yaml` is run on an untampered archive
- **THEN** it succeeds and prints the same number of examples and the same coverage as the record lists for `1.0.0`

#### Scenario: Re-running an archive alone
- **WHEN** `semforge verify --tests example-1.0.0.kms.zip` is run without a record
- **THEN** it runs the tests, prints the examples and the coverage, and says that no release record was compared

### Requirement: The coverage threshold is a package setting
`tests.coverage` SHALL be shown with the other package settings, together with the default of 80 when it is not declared, and SHALL be editable where the other settings are.

#### Scenario: Default threshold shown
- **WHEN** a package does not declare `tests.coverage`
- **THEN** `semforge test --coverage` and the editor's project view show the threshold as 80, marked as the default

### Requirement: Raise the version
The SDK SHALL provide `semforge version patch|minor|major [PATH]`, which raises the corresponding part of `version` in `kms.yaml`, resets the parts after it to 0, and changes nothing else in the file.

#### Scenario: Minor raise
- **WHEN** `semforge version minor` is run on a package at version `1.2.3`
- **THEN** `kms.yaml` declares `version: 1.3.0` and its other lines, comments included, are unchanged

### Requirement: The editor warns when a published package changes
When an edit made through the SDK or the editor changes the content of a package whose current version is published, the SDK SHALL warn once per version that the version must be raised and offer the next patch, minor and major version. It SHALL NOT block the edit.

#### Scenario: First edit after publishing
- **WHEN** a constraint is edited in a package whose version `1.0.0` is published
- **THEN** the edit is made, a warning says that `1.0.0` is published, and `1.0.1`, `1.1.0` and `2.0.0` are offered

#### Scenario: Draft version
- **WHEN** the same edit is made after the version was raised to `1.0.1`, which is not published
- **THEN** no warning is shown

### Requirement: Commands accept an archive
Every command that reads a package (`validate`, `test`, `check`, `diff`) SHALL also accept the path of an archive. The archive SHALL be verified before it is read, and the command SHALL give the same results as on the directory it was packed from. Commands that change a package SHALL refuse an archive and say that it is read-only.

#### Scenario: Validate an archive
- **WHEN** `semforge validate example-1.0.0.kms.zip` is run
- **THEN** it reports the same violations and exit code as `semforge validate semantic-model/kms/example`

#### Scenario: Edit an archive
- **WHEN** a command that writes to the package is given an archive
- **THEN** it changes nothing and reports that a packed package is read-only

### Requirement: Names outside the contract keep loading and are reported
The SDK SHALL keep loading packages that use names the contract does not allow (`semforge.yaml` as descriptor, `kmsPackage`, `main.jsonld`, `model.jsonld`, `shapes/`, a role present in two forms), so that existing packages keep working. `semforge verify` SHALL report each such name with the conforming one and fail, and `semforge pack` and `publish` SHALL refuse such a package.

#### Scenario: Legacy descriptor
- **WHEN** a package has `semforge.yaml` and no `kms.yaml`
- **THEN** `semforge validate` works as before, and `semforge verify` fails naming `semforge.yaml` and the conforming name `kms.yaml`

### Requirement: New packages conform
`semforge new` SHALL create a package that passes `semforge verify`: a `kms.yaml` declaring `name`, `version: 0.1.0` and `format: 1`, the model-instance role named `model-instance.jsonld`, its test cases in `tests/` (`model/tests/` for a grouped model), and a local NGSI-LD vocabulary copied into the package rather than referred to outside it. The package SHALL pass `semforge check` without errors and `semforge test` without findings about NGSI-LD terms, without network access.

#### Scenario: Fresh package verifies
- **WHEN** `semforge new demo` is run and then `semforge verify demo`
- **THEN** verification succeeds, and the test cases are in `demo/model/tests/`

#### Scenario: Fresh package passes its checks offline
- **WHEN** `semforge new demo` is run on a machine without network access and without `SEMFORGE_NGSILD`, and then `semforge check demo` and `semforge test demo`
- **THEN** `check` reports no error, `test` reports no NGSI-LD term as undeclared, and nothing is fetched

### Requirement: New takes a name or an empty directory
`semforge new` SHALL take a name, which becomes a new directory, or a directory, which SHALL be empty if it exists.

#### Scenario: A directory that is not empty
- **WHEN** `semforge new plant` is run where `plant/` holds a file
- **THEN** nothing is written, and the report says that `plant` is not empty

### Requirement: A directory of packages lists each package once
When the SDK or the editor looks for packages below a directory such as `semantic-model/kms`, it SHALL list each package once, identify a symbolic link to a package as that package, and mark the package that `default` links to as the default.

#### Scenario: Opening kms in the editor
- **WHEN** `semantic-model/kms` is opened in the editor
- **THEN** the editor offers `example` once, marked as the default, and does not offer `default` as a second package

### Requirement: Verify the release record against its history
`semforge verify --against REF DIRECTORY` SHALL also compare the package's `.kms/releases.yaml` with its earlier records at the git ref `REF`. It SHALL exit 2, naming version, field and both values, when the record breaks the contract's rules on it; pass when entries were only appended or there is no earlier record, and say which; and exit 2 for an archive, a directory outside git or an unknown `REF`.

#### Scenario: Unchanged record
- **WHEN** `semforge verify --against origin/main semantic-model/kms/example` is run and the record equals the one on `origin/main`
- **THEN** it succeeds and says how many entries it kept and that none were appended

#### Scenario: Changed date
- **WHEN** the date of the entry `1.0.0` was changed from `2026-11-07` to `2026-11-08`
- **THEN** it exits 2 with a report that names `1.0.0`, the date, `2026-11-07` and `2026-11-08`

#### Scenario: Moved package
- **WHEN** the package was moved since `REF` and `REF` has no record at its path
- **THEN** it compares with the record of the package of the same name at `REF`, and a report names that package's path at `REF`

#### Scenario: No record at the ref
- **WHEN** `REF` has no `.kms/releases.yaml` at the package's path and no package of its name with one
- **THEN** it succeeds and says that there is nothing to keep

#### Scenario: Record at the ref that cannot be read
- **WHEN** `REF` lists the record at the package's path, but reading it fails
- **THEN** it exits 2 and says that the record at `REF` cannot be read, instead of taking the record as absent

#### Scenario: Archive
- **WHEN** `semforge verify --against origin/main example-1.0.0.kms.zip` is run
- **THEN** it exits 2 and says that an archive has no history

#### Scenario: Unknown ref
- **WHEN** `REF` names no commit, as in a shallow clone that has not fetched it
- **THEN** it exits 2 and says that `REF` is not a commit

### Requirement: Tests run offline unless fetching is allowed
`semforge verify --tests` and `semforge publish` SHALL run a package's tests offline, as the KMS package contract defines it. With `--allow-network` they SHALL fetch remote JSON-LD contexts and the NGSI-LD vocabulary that neither the package nor the SDK holds, and allow nothing else. When the tests use `SERVICE` or cannot run, both SHALL say why, naming what is concerned, and exit with code 2; `semforge publish` SHALL then write and record nothing.

#### Scenario: Verifying a package whose rule uses SERVICE
- **WHEN** `semforge verify --tests` is run, with or without `--allow-network`, on a package whose SPARQL rule of shape `ex:RemoteRuleShape` uses `SERVICE`
- **THEN** it names `ex:RemoteRuleShape` and the service, opens no connection and exits with code 2

#### Scenario: Publishing a package whose rule uses SERVICE
- **WHEN** `semforge publish` is run, with or without `--allow-network`, on that package
- **THEN** no archive is written, `.kms/releases.yaml` is unchanged, the rule is named, no connection is opened and the exit code is 2

#### Scenario: Publishing a package whose tests cannot run
- **WHEN** `semforge publish` is run on a package whose tests cannot run, for instance because the validator refuses its shapes
- **THEN** it reports "not published; nothing written" and that the tests do not run, with the reason, writes nothing and exits with code 2

#### Scenario: Verifying a package whose tests cannot run
- **WHEN** `semforge verify --tests` is run on a package whose tests cannot run, for instance because a context answers 404, is not JSON, names no file or is not a valid URL
- **THEN** it reports that the tests do not run, with the reason, and exits with code 2

#### Scenario: Fetching a remote context
- **WHEN** `semforge verify --tests --allow-network` is run on a package whose model also names a remote context that is not pinned
- **THEN** the context is fetched, this machine's cache of fetched contexts is not read, and it exits with code 0 when the examples meet their expectations

### Requirement: The SDK ships the NGSI-LD core context
The SDK SHALL ship, byte for byte and checked by its hash on every read, the NGSI-LD core context that the packages it creates name, together with the copyright and licence under which ETSI publishes it, so that a package's tests need no network to resolve it.

#### Scenario: A new package offline
- **WHEN** a package created by `semforge new` is verified with `--tests` on a machine without network access
- **THEN** its context, which names the NGSI-LD core context, resolves, and the tests run

#### Scenario: A changed copy
- **WHEN** the shipped copy of the core context differs from the hash the SDK pins
- **THEN** the tests do not run, and the report names the copy

### Requirement: The SDK ships the official NGSI-LD vocabulary
The SDK SHALL ship, byte for byte and checked by its hash on every read, the official NGSI-LD vocabulary, so that a package naming it needs no network to run its tests. The SDK SHALL also ship the repository's complete NGSI-LD vocabulary (`semantic-model/ontology/ngsild.ttl`), byte for byte, and `semforge new` SHALL copy it into a new package as `vocabulary/ngsild.ttl` and declare it there, unless `SEMFORGE_NGSILD` names another one.

#### Scenario: A package naming the official vocabulary
- **WHEN** a package whose `ngsild:` names the official vocabulary URL with its `sha256` is verified with `--tests` on a machine without network access
- **THEN** the vocabulary resolves from the shipped copy, and the tests run

#### Scenario: A new package carries the complete vocabulary
- **WHEN** `semforge new demo` is run without `SEMFORGE_NGSILD`
- **THEN** `demo/vocabulary/ngsild.ttl` is byte for byte the repository's `semantic-model/ontology/ngsild.ttl`, and `demo/kms.yaml` declares `ngsild: {source: vocabulary/ngsild.ttl}`

#### Scenario: The shipped copy stays the repository's
- **WHEN** `semantic-model/ontology/ngsild.ttl` changes and the SDK's copy does not
- **THEN** the SDK's tests fail, naming both files

### Requirement: check reports the shapes the platform cannot compile
`semforge check` SHALL report, as an error with the code of the target profile, every shape that shacl2flink's profile cannot express, with the file and line of the shape, and exit 1. Such a shape would never be validated on the platform.

#### Scenario: A constraint outside the profile
- **WHEN** `semforge check` is run on a package with a shape that shacl2flink's profile cannot express
- **THEN** it lists that shape with the profile's code at its file and line, and exits 1

### Requirement: Add a file to a role
`semforge add <file> --as knowledge|shacl|model` SHALL copy the file into that role of the package at `--to`, or of the package the current directory is in. When the role is one file with content, it SHALL become a directory of the same role, with the old file kept in it under its name and the new file beside it. When the role is a directory, the file SHALL be added to it.

#### Scenario: An ontology into a role file
- **WHEN** `semforge add plant.ttl --as knowledge --to demo` is run and `demo` holds `knowledge.ttl`
- **THEN** `demo/knowledge/knowledge.ttl` holds the former content, `demo/knowledge/plant.ttl` the new file, and `demo/knowledge.ttl` no longer exists

#### Scenario: Into a role directory
- **WHEN** `semforge add rules.ttl --as shacl --to demo` is run and `demo` holds `shacl/`
- **THEN** `demo/shacl/rules.ttl` is added and the other files of `shacl/` are unchanged

#### Scenario: Entities into a grouped model
- **WHEN** `semforge add plant.jsonld --as model --to demo` is run and `demo` holds `model/model-instance.jsonld`
- **THEN** `demo/model/model-instance/model-instance.jsonld` and `demo/model/model-instance/plant.jsonld` hold the model

### Requirement: A file that cannot be added changes nothing
`semforge add` SHALL refuse, change nothing and exit 2 when the role already holds a file of that name, when the file does not parse as the role's format (Turtle for knowledge and shacl, JSON-LD with NGSI-LD entities for the model), or when the package does not load with the file. The report SHALL say why.

#### Scenario: A name clash
- **WHEN** the role is a directory that already holds `plant.ttl`, and `semforge add plant.ttl --as knowledge` is run
- **THEN** nothing is changed, the report names `plant.ttl`, and the exit code is 2

#### Scenario: A file that does not fit the role
- **WHEN** `semforge add plant.ttl --as model` is run
- **THEN** nothing is changed, the report says that the model takes JSON-LD, and the exit code is 2

#### Scenario: A file that does not parse
- **WHEN** `semforge add broken.ttl --as shacl` is run on a file that is not valid Turtle
- **THEN** nothing is changed, the report names the file and the line, and the exit code is 2

### Requirement: add reports what the file changed
After adding a file, `semforge add` SHALL report what the file added (classes for knowledge, shapes for shacl, entities for the model), the errors `semforge check` finds, and the violations of the model that were not there before. It SHALL exit 0 when the file was added and 1 when `semforge check` reports an error. With `--dry-run` it SHALL give the same report and write nothing.

#### Scenario: What an ontology adds
- **WHEN** `semforge add plant.ttl --as knowledge --to demo` adds a file that declares the class `plant:Press`
- **THEN** the report names `plant:Press`, and the exit code is 0

#### Scenario: New violations
- **WHEN** `semforge add plant.jsonld --as model --to demo` adds an entity that breaks a constraint
- **THEN** the report names that violation as new, and the exit code is 0

#### Scenario: Dry run
- **WHEN** `semforge add plant.ttl --as knowledge --dry-run` is run
- **THEN** the package's files are unchanged, and the report is the one the command would give without `--dry-run`
