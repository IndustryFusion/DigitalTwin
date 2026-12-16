## ADDED Requirements

### Requirement: Each instance example shows how to compact its package
`translate_pumpExample.make`, `translate_laserExample.make` and `translate_simpleExample.make` SHALL each provide a
`compact` target that compacts the package written by `package` with `semforge compact` into
`opcua-<example>-compact` beside it (`opcua-pumps-compact`, `opcua-laser-compact`, `opcua-simple-compact`). The
`package` target SHALL stay as it is: the generated package keeps its whole type system.

#### Scenario: Pump compact target
- **WHEN** `make -f translate_pumpExample.make package compact` is run in `semantic-model/opcua`
- **THEN** `semantic-model/kms/opcua-pumps-compact` is written, passes `semforge verify`, declares `compactedFrom`
  with the digest of `semantic-model/kms/opcua-pumps`, and holds fewer knowledge triples

### Requirement: The compacted example packages are built and checked in CI
`make kms-packages` SHALL also compact each example package, and `make kms-packages-check` SHALL verify each
compacted package with `semforge verify`. The CI job that generates the example packages SHALL run both and the
comparison of each package with its compacted form; a failure SHALL fail the build and name the package.

#### Scenario: Compacted packages in CI
- **WHEN** the CI job generating the OPC UA example packages runs
- **THEN** `opcua-pumps-compact`, `opcua-laser-compact`, `opcua-simple-compact` and the compacted EURange package
  (`opcua-pumps-eurange`, which raises an alert) are written, verified, and
  compared with their sources

#### Scenario: Nothing to commit
- **WHEN** the compacted packages have been generated in a working copy
- **THEN** `git status` shows no new files under `semantic-model/kms`
