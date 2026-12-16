## MODIFIED Requirements

### Requirement: New packages conform
`semforge init` and `semforge new` SHALL create a package that passes `semforge verify`: a `kms.yaml` declaring `name`, `version: 0.1.0` and `format: 1`, the model-instance role named `model-instance.jsonld`, and a local NGSI-LD vocabulary copied into the package rather than referred to outside it. The package SHALL pass `semforge check` without errors and `semforge test` without findings about NGSI-LD terms, without network access.

#### Scenario: Fresh package verifies
- **WHEN** `semforge init` is run in an empty directory and then `semforge verify` on it
- **THEN** verification succeeds

#### Scenario: Fresh package passes its checks offline
- **WHEN** `semforge new demo` is run on a machine without network access and without `SEMFORGE_NGSILD`, and then `semforge check demo` and `semforge test demo`
- **THEN** `check` reports no error, `test` reports no NGSI-LD term as undeclared, and nothing is fetched

### Requirement: The SDK ships the official NGSI-LD vocabulary
The SDK SHALL ship, byte for byte and checked by its hash on every read, the official NGSI-LD vocabulary, so that a package naming it needs no network to run its tests. The SDK SHALL also ship the repository's complete NGSI-LD vocabulary (`semantic-model/ontology/ngsild.ttl`), byte for byte, and `semforge init` and `semforge new` SHALL copy it into a new package as `vocabulary/ngsild.ttl` and declare it there, unless `SEMFORGE_NGSILD` names another one.

#### Scenario: A package naming the official vocabulary
- **WHEN** a package whose `ngsild:` names the official vocabulary URL with its `sha256` is verified with `--tests` on a machine without network access
- **THEN** the vocabulary resolves from the shipped copy, and the tests run

#### Scenario: A new package carries the complete vocabulary
- **WHEN** `semforge new demo` is run without `SEMFORGE_NGSILD`
- **THEN** `demo/vocabulary/ngsild.ttl` is byte for byte the repository's `semantic-model/ontology/ngsild.ttl`, and `demo/kms.yaml` declares `ngsild: {source: vocabulary/ngsild.ttl}`

#### Scenario: The shipped copy stays the repository's
- **WHEN** `semantic-model/ontology/ngsild.ttl` changes and the SDK's copy does not
- **THEN** the SDK's tests fail, naming both files
