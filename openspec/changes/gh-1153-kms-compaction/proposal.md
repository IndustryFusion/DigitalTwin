# Proposal

Issue: #1153

## Why

A KMS package's knowledge holds far more than validation reads. A package
built from an OPC UA model carries the whole `owl:imports` closure of its
companion specifications: descriptions, display names, node ids, method and
reference definitions of every imported type. All of it goes into the `rdf`
table, into Kafka (`iff.rdf`) and into the state of every join that reads the
knowledge. The Flink job graph does not depend on its size, but the state,
the snapshots and the deploy time do: a prepared deploy of the public OPC UA
pumps package took 123 s to running and 218 s in total, and part of that is
the new job reading the knowledge and building its state.

The decision on #1153: the reduction happens **in packaging, with a SemForge
command**. The package that SemForge validates and runs the tests on is then
byte for byte the package that is deployed. A reduction later in the pipeline
would validate one knowledge and deploy another.

## What Changes

- **`semforge compact <package> -o <dir>`** writes the compacted form of a
  package: the same package with a knowledge that holds only the triples the
  package's shapes, SPARQL constraints, rules and targets can read. `--pack`
  packs it beside the directory.
- **What is kept is derived from the package and documented:** every
  `rdf:type` and `rdfs:subClassOf` triple, every triple whose predicate a
  shape's path, target or property-pair constraint names, every triple whose
  predicate is an IRI in a SPARQL query of the shapes, and the few
  triples the compile reads about the shapes' own terms (the `rdfs:label` of a
  severity, the `rdfs:domain` of a `sh:targetSubjectsOf` predicate).
- **Compaction refuses what it cannot prove:** a SPARQL triple pattern with a
  variable predicate that can match knowledge triples, a negated property
  path, a closed shape, a package with components (assemble it first). A
  variable predicate whose object is an NGSI-LD attribute
  (`$this ?a [ ngsi-ld:hasValue ?v ]`) reads entity data, not knowledge, and
  does not block compaction.
- **The compaction checks itself:** before it writes anything it validates
  the main model and every example against the full and the compacted
  knowledge, and refuses when one result differs.
- **The compacted form records what it is:** `compactedFrom` in `kms.yaml`
  names the source package's digest, the SemForge version and the number of
  knowledge triples before and after. It keeps the examples, so its tests run
  again on it. It is not published: the source is.
- **The OPC UA example makefiles show how to compact a package:** a
  `compact` target beside `package`, writing `opcua-<example>-compact`; CI
  generates, compacts and checks the compacted packages.
- **CI proves equality:** shacl2flink compiles a package and its compacted
  form to the same statements, and SQLite gives the same verdicts on the main
  model and every example, for the e2e KMS, `kms/example` and the generated
  OPC UA packages.
- **The deploy path is unchanged.** The KMS deployer and shacl2flink take the
  package as it is and reduce nothing.

## Capabilities

### New Capabilities
- `semforge-sdk/package-compaction`: the `semforge compact` command, what it
  keeps, when it refuses, its self-check and the record.

### Modified Capabilities
- `contracts/kms-package`: the compacted form of a package, and that a
  compacted package validates as its source does in every engine.
- `opcua/kms-packaging`: a `compact` target per example and the CI check of
  the compacted packages.

## Out of Scope

- Reducing the knowledge in the deploy path (KMS deployer, shacl2flink).
- Compacting the shapes or the model.
- A finer rule that keeps only the `rdf:type` and `rdfs:subClassOf` triples of
  the classes the shapes and the data reach. The predicate rule is simpler and
  provable; a finer rule can follow once the numbers show it is worth it.
- Compacting a package with a closed shape or with a variable predicate over
  the knowledge (refused, with the reason).
- SemForge commands other than validation and tests (`explain`, `check`, the
  editor) on a compacted package: labels and descriptions are gone there by
  design. Authoring works on the source package.

## Impact

- **SemForge SDK** (`semantic-model/SemForge-SDK`): the new command and its
  tests.
- **OPC UA tools** (`semantic-model/opcua`): `compact` targets, the
  `kms-packages` and `kms-packages-check` targets, the CI job
  `opcua-kms-packages`.
- **shacl2flink** (`semantic-model/shacl2flink`): a test that compares a
  package and its compacted form; no change to the build or the deploy.
- **Contract between components:** `contracts/kms-package` gains the
  compacted form, a format 1 package with one more descriptor field. Readers
  of packages that do not know `compactedFrom` keep working: names outside the
  contract keep loading and are reported.
