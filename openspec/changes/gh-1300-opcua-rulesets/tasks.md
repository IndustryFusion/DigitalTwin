## 1. nodeset2owl: model version and standard JSON

- [ ] 1.1 Record the `<Model>` element's `Version` as `owl:versionInfo` and its `PublicationDate` as `dcterms:issued` (`xsd:dateTime`) on the ontology; write neither when the nodeset declares none; drop the fixed `0.1`. Verified by unit tests (core 1.05.03, Pumps 1.0.0, a model without both) and by the regenerated expected outputs of the nodeset2owl tests.
- [ ] 1.2 Leave non-finite numbers out of structure JSON: drop a field whose value is NaN or ±Infinity, and write with non-finite numbers refused, so that a missed case fails loudly. Verified by unit tests for a `Range` with `Low` NaN, with both limits infinite, and a nested structure, each parsed back with a strict JSON parser.

## 2. shacl2flink: SPARQL compiler

- [ ] 2.1 Compile a sub-attribute of an attribute instance (`?a <sub-attribute> ?s`, blank node or named instance) to the join on `parentId` and entity, with its payloads read like an attribute's, for SQLite and Flink; refuse a sub-attribute of a sub-attribute, a sub-attribute without its instance and a variable predicate for a sub-attribute by name. Verified by unit tests of the compiler and sql-cases covering the scenarios "The value of a sub-attribute" and "With a variable attribute", and refusal tests for each refused form.
- [ ] 2.2 Compile `ngsild:hasJSON` on an attribute or sub-attribute; allow its variable only in `ifn:jsonNumber` and `BOUND`, refuse other uses by name. Verified by unit tests for "JSON of a sub-attribute" and "JSON compared as a text".
- [ ] 2.3 Compile `ifn:jsonNumber` with constant keys to `JSON_VALUE` (Flink) and `json_extract` (SQLite), followed by the platform's number check; refuse a variable key. Verified by unit tests and an sql-case covering "Present" and "Missing or not a number" (integer, double, exponent, numeric string, text, object, missing key, invalid JSON) with the same results in SQLite and Flink.
- [ ] 2.4 Ladder method: compile the new forms where the ladder supports them, otherwise fail the build naming the form. Verified by a test that builds a sub-attribute constraint with `ladder` and checks the result or the named refusal.
- [ ] 2.5 Alert text: for a SPARQL constraint whose `sh:message` names a variable, aggregate the distinct messages of all solutions, sorted, joined with `; ` (Flink `ARRAY_JOIN(ARRAY_SORT(ARRAY_AGG(DISTINCT …)))`, SQLite ordered `group_concat` over distinct messages); keep the maximum for constant messages. Verified by sql-cases for "Two solutions" and "Constant message", and by a streaming test (bats) for "A solution changes" that counts the alert records.
- [ ] 2.6 Register `ifn:jsonNumber` as an rdflib custom function in `tests/pyshacl-compare` and add a fixture with a sub-attribute JSON range. Verified by `make test-pyshacl-compare` reporting no divergence for it ("Three engines").
- [ ] 2.7 Document the new forms, the function and the alert text in the supported-features documentation, including SQLite 3.44 as the minimum. Verified by review against the delta spec.

## 3. The core rule set

- [ ] 3.1 Create `semantic-model/opcua/rulesets/core/` as the format-1 package `uarules-core` 1.0.0: a knowledge document with the rule set's ontology and the restated core terms, an empty model instance, the shacl directory. Verified by `semforge verify` and by the comparison of its core-namespace triples with the generated pump package's knowledge ("Nothing new about the specification's terms").
- [ ] 3.2 Write `shacl/eurange.ttl` (decision 9 of design.md) with the message, the severity warning and `dcterms:source "OPC 10000-8, 5.3.2"`. Add examples, each with entities typed `opcua:BaseObjectType`: inside, on each bound, above, below, one bound missing, empty range, `Low > High`, a text value, and two attributes out of range in one entity (the alert text). Verified by `semforge verify --tests`: all examples meet their expectations, coverage 100 %.
- [ ] 3.3 Add `rulesets/catalog.yaml` with the core entry (`http://opcfoundation.org/UA/`, `core`, `1.0.0`, supports `1.05`), and a rule-set check: each rule document holds one shape with one `sh:sparql`, a message, a severity and a source, and the catalogue versions match the descriptors. Verified by unit tests for "A second constraint in one shape" and "Catalogue behind the rule set".
- [ ] 3.4 CI: verify, test, check and pack every rule set in the Build workflow. Verified by the Build run on the Pull Request, and by a local run with a rule without an example that fails naming the coverage.
- [ ] 3.5 Run the rule in shacl2flink: an sql-tests case (SQLite) and a streaming case (bats) on the `EURange` examples, covering "Inside, on a bound, outside", "One bound missing", "Nothing to judge", "Back in range", "Two attributes out of range" and "A new value still out of range". Verified by the suites.

## 4. owl2kms: combining rule sets

- [ ] 4.1 Look up the catalogue for each copied ontology IRI; build the package with the matching rule sets as components and assemble it into a format-1 package with `assembledFrom`; note specifications without a rule set. Verified by unit tests and by the pump package ("Pump example", "The package as a component").
- [ ] 4.2 Add `--rulesets all|none|<list>` with the default `all`; fail on an unknown abbreviation. Verified by unit tests for "None" and "Unknown abbreviation".
- [ ] 4.3 Compare the recorded specification version with the supported versions: hold with a warning for another minor version, leave out with a warning for another major version or none recorded. Verified by unit tests for "Supported version", "Another minor version" and "Another major version".
- [ ] 4.4 Add a public test nodeset (on DI or Pumps) whose analog variable has an `EURange` of 0.0 to 400.0 and an instance with an out-of-range value, an owl2instances case with its expected output, and a package built from it by owl2kms and shacl2flink. Verified by the owl2instances suite and by a SQLite run of the package raising the alert ("Alert in the package").
- [ ] 4.5 A consuming format-2 package with the generated package as a component and an override deactivating the `EURange` shape, assembled and built by shacl2flink. Verified by a test showing no `EURange` alert and unchanged other constraints ("EURange switched off").
- [ ] 4.6 Update the opcua packages CI job and `make kms-packages(-check)` to build with the rule sets (the job already installs the SemForge SDK). Verified by the CI run and by `make kms-packages-check` locally, with the package digests reproducible across two builds.
- [ ] 4.7 Measure the shacl2flink build time of the generated pump package with and without the core rule set, and report it in the Pull Request. Verified by the numbers in the Pull Request.

## 5. SemForge SDK

- [ ] 5.1 Name added and removed rule shapes in the report of `semforge component update`, with the note on new alerts. Verified by unit tests for "A minor version with a new rule" and "A rule removed".
- [ ] 5.2 Register `ifn:jsonNumber` for the SDK's SPARQL evaluation in tests, validation and test cases. Verified by unit tests for "A rule set's examples" and "A bound that is missing".

## 6. The EURange an instance carries (after #1276 is merged)

- [ ] 6.1 In owl2instances, give an instance variable its own non-empty `EURange`, otherwise the nearest declaration's non-empty one. Verified by unit tests for "Own range" and "Range of the declaration", and by the owl2instances case of 4.4 extended with an instance without its own range.

## 7. Verification on the platform

- [ ] 7.1 With the maintainers' agreement for the local cluster: deploy the package of 4.4, send an out-of-range value, an in-range value and a second out-of-range value; check that the alert is raised, cleared, and that a changed out-of-range value does not re-send it to Alerta. Compare the job's throughput with and without the rule set under the same load. Verified by the report in the Pull Request.
- [ ] 7.2 Report the result per scenario of the delta specs in the Pull Request. Verified by the Pull Request description.
