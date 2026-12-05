# Tasks

Unit tests run in `Build`: shacl2flink's `pytest` (`make test`, files under `semantic-model/shacl2flink/tests/`) and the SQL tests (`make test-kms`, `tests/sql-tests/tests.sh`, against SQLite). End-to-end in Flink: `test-flink-e2e` deploys `tests/e2e-kms` with the defaults, so the existing suites (`test-shacl-flink-e2e`, `test-shacl-flink-scorpio-e2e`, `test-shacl-flink-resync`) run on the shared form in the `flink` and `flink-ladder` shards, the `flink-throughput` shard runs its load on it, and the nightly K8s test runs all of them. A new bats test checks the running job's plan.

## 1. The generator

- [ ] 1.1 The kind templates name their event, text and condition (the count templates also the counted expression); the branch form renders them in place. Verified by `tests/test_shared_joins.py` (the branch form keeps every kind's event) and the existing statement tests of `tests/test_lib_shacl_properties_to_sql.py`. (Requirement "The switch back to one branch per kind", scenario "The flag".)
- [ ] 1.2 One list of kinds per statement and `lib/shared_joins.py`: the shared form reads the chain once, fans out by a correlated `UNNEST` of an array built from the row, one `GROUP BY`, `HAVING kind <> 0 OR` the count's own; the SQLite form with a table of kinds. Verified by `tests/test_shared_joins.py` (`test_the_chain_has_one_consumer` with and without node focus). End-to-end in Flink: the plan test of 3.1 and the suites of `test-flink-e2e`. (Requirement "One read of the join chain for all constraint kinds", scenarios "The generated statements", "The fan-out is built from the row".)
- [ ] 1.3 No state TTL hint in the shared form. Verified by `tests/test_shared_joins.py`. (Scenario "No state TTL".)
- [ ] 1.4 The default and the switch: `--shared-joins`/`--no-shared-joins`, `SHACL2FLINK_SHARED_JOINS`, `make build|flink-deploy SHARED_JOINS=0`; the flag wins. Verified by `tests/test_shared_joins.py` (`test_shared_by_default_and_switchable_by_environment`, `test_the_generator_flag_switches_back`) and a `make build SHARED_JOINS=0` whose SQL has one branch per kind. (Requirement "The switch back to one branch per kind", scenarios "The flag", "The environment".)

## 2. The same alerts

- [ ] 2.1 An SQLite run of both forms over hand-made entities: every kind, attributes at depth 1 and 2, two datasetIds, a deleted attribute, a deleted and re-created entity; the alerts are equal. Verified by `tests/test_shared_joins.py` (`test_shared_reports_what_the_branches_report`). End-to-end in Flink: the suites of `test-flink-e2e`, which assert alerts after violations, fixes, deletes and re-creations, on the shared default. (Requirement "The same alerts as one branch per kind", scenarios "Every kind", "Retractions".)
- [ ] 2.2 The SQL tests on the default form with unchanged expectations; the textual test of the counted expressions reads the shared form's counted column too. Verified by `make test-kms` and `tests/test_delete_semantics.py` in `Build`. (Requirement "The SQLite checks are the oracle of both forms".)

## 3. End-to-end

- [ ] 3.1 A bats test in the `test-flink-e2e` run: the running job's plan reads each shared statement's join chain once (one `Correlate` per shared statement, as many as the build reports). Verified by a passing `flink` shard. (Scenario "The plan of the e2e package".)

## 4. Documentation

- [ ] 4.1 The shacl2flink README: a section on the shared join chain (what it reads once, the default, the switch, that switching needs a fresh start with its re-snapshot, the effect on the example and the e2e package). Verified by review. (Scenario "Switching needs a fresh start".)

## 5. Verification

- [ ] 5.1 Flink comparison of both forms outside CI: a synthetic package and the kms corpus, phases of violations, fixes, deleted attributes, a second datasetId, entity deletes and re-created entities; compare the final upsert state of the trigger topic and the alerts after every phase, and report it in the Pull Request. (Requirement "The same alerts as one branch per kind".)
- [ ] 5.2 Throughput of both forms on synthetic packages (20,000 and 100,000 constraints, RocksDB and HashMap) and the plan of the public packages, reported in the Pull Request. (Design, D5.)
- [ ] 5.3 Check every scenario of the delta spec against the implementation and report the result per scenario in the Pull Request. Verified by the report.
