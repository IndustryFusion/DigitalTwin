## ADDED Requirements

### Requirement: The compacted form of a package
The compacted form of a package SHALL be a valid format 1 package with the source's name and version, its shapes,
model, context, vocabulary and examples suite unchanged, and one knowledge document holding the triples of the
source's knowledge that its validation reads.

#### Scenario: Members of a compacted form
- **WHEN** `kms/example` is compacted
- **THEN** the compacted form passes `semforge verify`, and its shapes, model, context, vocabulary and examples are
  byte for byte those of `kms/example`

### Requirement: A compacted form records its source
The descriptor of a compacted form SHALL declare `compactedFrom` with the source package's digest (`digest`), the
version of the SemForge SDK that compacted it (`semforge`) and the number of knowledge triples before and after
(`knowledge: {before, after}`).

#### Scenario: Record of a compaction
- **WHEN** a package with the digest `sha256:abc…` and 495 knowledge triples is compacted to 237 by SemForge 0.9.0
- **THEN** its compacted form's `kms.yaml` declares `compactedFrom: {digest: sha256:abc…, semforge: 0.9.0,
  knowledge: {before: 495, after: 237}}`

### Requirement: The deploy path takes a package as it is
Every reader of packages SHALL treat a compacted form as a package like any other, and a package without
`compactedFrom` as before. The deploy path (the KMS deployer and shacl2flink) SHALL reduce no package's knowledge.

#### Scenario: Deployed as it is
- **WHEN** the KMS deployer deploys the archive of a compacted form
- **THEN** the `rdf` table holds the closure of the compacted knowledge, and nothing else is removed

#### Scenario: A package that is not compacted
- **WHEN** a package without `compactedFrom` is validated, built or deployed
- **THEN** it is handled as before this change

### Requirement: SemForge validates a compacted package as its source
The SemForge SDK SHALL give a package and its compacted form the same validation results on the main model and the
same test results on every example.

#### Scenario: Tests and validation of kms/example
- **WHEN** `semforge validate` and `semforge test` are run on `kms/example` and on its compacted form
- **THEN** both give the same results

### Requirement: shacl2flink compiles a compacted package to the same statements
shacl2flink SHALL compile a package and its compacted form to the same files except those of the `rdf` table, so
that Flink plans the same statements. The compacted form's `rdf` table SHALL hold no row the source's lacks, and the
same rows of `rdf:type`, `rdfs:subClassOf` and every `owl:TransitiveProperty`: what its closure is built from.

#### Scenario: Statements of kms/example
- **WHEN** `kms/example` and its compacted form are built with shacl2flink
- **THEN** every output file except `rdf.sqlite` and `rdf.postgres` is identical, every row of the compacted `rdf`
  table is a row of the source's, and the rows of `rdf:type`, `rdfs:subClassOf` and every transitive property are
  identical

### Requirement: SQLite raises the same alerts on a compacted package
SQLite SHALL raise the same alerts for a package and for its compacted form, on the main model and on every
example.

#### Scenario: Alerts of kms/example
- **WHEN** the main model and each example of `kms/example` are run in SQLite with both forms
- **THEN** each raises the same alerts with both

### Requirement: CI compares packages with their compacted forms
CI SHALL compare the e2e KMS, `semantic-model/kms/example` and the generated OPC UA example packages with their
compacted forms as the requirements above state, print the knowledge triples and `rdf` table rows of both forms,
and fail naming the package and the model that differ.

#### Scenario: Generated OPC UA package
- **WHEN** the generated `opcua-pumps` package and its compacted form are compared
- **THEN** the comparison passes, and the output states the knowledge triples and `rdf` table rows of both

#### Scenario: A difference fails CI
- **WHEN** a compacted form raised another alert than its source on one example
- **THEN** the check fails and names the package and the example
