# Tasks

Unit tests run in `Build` (job `shacl2flink`): `pytest` over `semantic-model/shacl2flink/tests/` with coverage, the SQL tests (`make test-kms`), `test-components`, `test-opcua-shapes` and `test-pyshacl-compare`, all of which run `make build`-like translations. There are two end-to-end paths:
- the `opcua-kms-packages` job of `Build` generates the OPC UA packages with `make kms-packages` and runs `make test-opcua-rulesets`, which builds the generated EURange pump package, whose knowledge is a `knowledge/` directory, with `make build` and checks its alert in SQLite. It is the only path that runs the knowledge merge;
- the K8s e2e shards `flink` and `flink-deploy` build `tests/e2e-kms` with `make build`, deploy it and run the validation suites. `tests/e2e-kms` holds a single `knowledge.ttl`, so they run every changed step except the knowledge merge. Byte equality with `main` on the reference packages and Jena's comparison of the merged knowledge are a manual check whose result goes into the Pull Request, since CI does not build `main` next to the branch.

## 1. Check generation

- [x] 1.1 Build the shapes graph once and share it between the rules and the properties translation; copy it only to add the RDFS closure. Verified by the unchanged outputs (task 4.1) and `tests/test_create_sql_check_from_shacl.py`.
- [x] 1.2 Answer the count-only and inverse-path shape queries by graph walks. Verified by `tests/test_shape_rows.py`, which compares every walk with its SPARQL query over every fixture shape set, plus edge cases.
- [x] 1.3 Look up the checks of a constraint id through an incremental index. Verified by `tests/test_lib_circuit_logic.py` (same checks, same order, also after checks are appended).

## 2. Model and RDF table

- [x] 2.1 Copy model, shapes and knowledge into one Oxigraph store and answer the attributes and tables queries there; the attributes query tests the subject's type with `FILTER EXISTS`. Verified by `tests/test_ngsild_models_engine.py`, which keeps the old query and compares old (rdflib) and new (Oxigraph) term by term over every value form.
- [x] 2.2 Build the RDF table's statement sets in linear time. Verified by `tests/test_create_rdf_table.py` and the unchanged outputs (task 4.1).

## 3. Knowledge merge and YAML

- [x] 3.1 `merge_rdf.py`: merge Turtle files with Oxigraph, per-file base and blank nodes, rdfpipe's lexical forms, each triple once, first prefix binding wins, deterministic. Verified by `tests/test_merge_rdf.py`, which also compares the merged triples with rdfpipe's:
  - "A triple in two files": `test_a_triple_in_two_files_is_written_once`;
  - "The same blank-node label in two files" and "A relative IRI": `test_blank_nodes_of_two_files_stay_apart_and_relative_iris_resolve_per_file`;
  - "Deterministic": `test_the_output_is_the_same_bytes_every_time`;
  - "Lexical forms": `test_typed_literals_take_the_form_rdflib_gave_them`;
  - "Equal strings and language tags": a new test with `"x"^^xsd:string` and an upper-case tag `"y"@EN`, read back as `"x"` and `"y"@en`;
  - "A prefix declared twice": `test_the_prefixes_are_the_files_first_ones` (both files bind `ex:` to different namespaces) and `test_the_merge_holds_the_triples_rdfpipe_wrote` (every IRI unchanged);
  - a file with an IRI rdflib reads and Oxigraph refuses is merged as rdfpipe merged it, so such a package still builds: `test_a_file_oxigraph_rejects_is_merged_as_rdfpipe_merged_it`;
  - the Makefile passes the knowledge files sorted, so the merge is deterministic on every make version.
- [x] 3.2 The Makefile merges the knowledge with `merge_rdf.py`; the shapes stay on `rdfpipe`. Verified by `make build` on the reference packages (task 4.1, scenario "A package with shape files") and end to end by the `opcua-kms-packages` job of `Build` (`make test-opcua-rulesets` on the generated EURange pump package).
- [x] 3.3 A faster YAML emitter for the ConfigMaps that writes ruamel's bytes. Verified by `tests/test_fast_yaml.py` against ruamel's emitter over random documents and SQL-shaped scalars.

## 4. Verification

- [x] 4.1 `make build` on `kms/example`, `tests/e2e-kms`, the generated `opcua-simple`, `opcua-laser`, `opcua-pumps`, `opcua-pumps-eurange` and a package with literals in every lexical form, on `main` and on the branch, with a fixed seed for rdflib's blank-node labels: every output file byte-identical (scenario "Reference packages"). Result in the Pull Request.
- [x] 4.2 The SQL test fixtures give the same outputs on `main` and on the branch, and `make test-kms` passes (scenario "The SQL tests").
- [x] 4.3 Jena's `rdfcompare` reports the knowledge merged by `rdfpipe` and by `merge_rdf.py` as equal for the generated `opcua-pumps` (scenario "The same triples as before").
- [x] 4.4 `make build` of `opcua-pumps`, regenerated with `make kms-packages` from the base commit, timed on `main` and on the branch on the same machine, within the bound (scenario "opcua-pumps"). Per-step times in the Pull Request.
- [x] 4.5 `make lint test` passes; coverage of the changed and added files above 80 %, stated in the Pull Request.
- [ ] 4.6 The K8s e2e shards `flink` and `flink-deploy` pass.
