# Tasks

## 1. Selection and refusals (semantic-model/SemForge-SDK)

- [ ] 1.1 Write unit tests first, on small packages in the test corpus, for every scenario of "What the compacted
  knowledge keeps" and "What compaction refuses": descriptions dropped, class hierarchy and every `rdf:type` kept,
  a SPARQL constraint's predicate, path expressions (sequence, alternative, inverse, `*`, `+`, `?`),
  property-pair constraints, `sh:targetSubjectsOf`/`sh:targetObjectsOf`, a triple rule, a SPARQL rule, a SPARQL
  target, a constraint component's validator, the severity label, the `rdfs:domain` of a `sh:targetSubjectsOf`
  predicate; the anchored attribute pattern (`$this ?a [ ngsi-ld:hasValue ?v ]` and `ngsi-ld:hasObject`)
  compacted, a variable predicate over the knowledge refused, an anchored pattern with an NGSI-LD triple in the
  knowledge refused, a negated property path, `sh:closed`, a query that does not parse, a package with
  components. Verify: the tests fail on main.
- [ ] 1.2 Implement the selection and the refusals. Verify: 1.1 passes.

## 2. Command, self-check, record (semantic-model/SemForge-SDK)

- [ ] 2.1 Write tests first for `semforge compact`: output written and verifying, `--pack`, the triple counts in
  the output, an output directory that is not empty, the source unchanged, `compactedFrom` (digest, SDK version,
  counts), the deterministic digest in two directories, the self-check passing on `kms/example` and failing on a
  selection made to drop a predicate a constraint reads (naming model and result), `semforge publish` refused on a
  compacted form, `semforge test` on the compacted form giving the source's results. Verify: the tests fail on
  main.
- [ ] 2.2 Implement the command, the self-check, the deterministic knowledge document, `compactedFrom` in the
  descriptor (format 1 contract) and the publish refusal. Verify: 2.1 passes; coverage of the new code above 80 %
  (`pytest --cov`), stated in the Pull Request.
- [ ] 2.3 Document the command and the rule of what is kept in the SDK README and `semantic-model/kms/README.md`.
  Verify: the rule in the README matches the requirement word for word in substance.

## 3. Proof in shacl2flink (semantic-model/shacl2flink)

- [ ] 3.1 Write `make test-compaction` (`tests/compaction/test.sh`): compact a package with the SDK, build both
  forms, require every output file except `rdf.sqlite` and `rdf.postgres` byte-identical, identical
  `rdfs:subClassOf` rows, and the same SQLite alerts on the main model and every example; print the knowledge
  triples and `rdf` rows of both. Verify: it fails when the compacted knowledge is edited to lose a triple a
  constraint reads (checked once by hand and by a bats test of the script on a broken fixture).
- [ ] 3.2 Run it in `Build` on the e2e KMS and `kms/example`. Verify: the CI log shows both compared.

## 4. OPC UA examples (semantic-model/opcua, CI)

- [ ] 4.1 Add the `compact` target to the three example makefiles; `kms-packages` compacts and
  `kms-packages-check` verifies the compacted packages. Verify: `make kms-packages kms-packages-check` passes
  locally and writes the three `-compact` packages; `git status` shows nothing new under `semantic-model/kms`.
- [ ] 4.2 Run `make test-compaction` on the three generated packages in the CI job `opcua-kms-packages`. Verify:
  the job log shows the comparisons pass.
- [ ] 4.3 Measure on the pumps package: knowledge triples and `rdf` table rows before and after, the time of
  `semforge compact` including its self-check. Verify: the numbers are in the Pull Request.

## 5. End to end and measurement

- [ ] 5.1 SemForge e2e (VS Code, CI): none needed: the command has no editor surface. The end-to-end proof is
  the chain test of 4.2 (OPC UA chain → package → compaction → shacl2flink build → SQLite verdicts) and 3.2.
  Verify: the Pull Request says so.
- [ ] 5.2 Deploy the public pumps package and its compacted form on a local cluster with the KMS deployer (with
  Marcel's go), and record the deploy time and the state size of each. Verify: the numbers are in the Pull
  Request, and the cluster is restored to its baseline afterwards.
