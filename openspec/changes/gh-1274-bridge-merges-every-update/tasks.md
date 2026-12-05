# Tasks

## 1. The broker contract

- [ ] 1.1 `test/context-broker/contract.js`: the check *Merge of typed and language-tagged values* merges an IRI value `{"@id": …}` along with the declared double and the language-tagged string, through a batch merge and a merge entity, and reads each back with its `@id`; A1's text names no bridge workaround. Verified: the context-broker workflow on the PR reports the check `ok` (A1 removed by the fork patch).
- [ ] 1.2 `test/context-broker/contract.js`: a check for the scenario *Sub-attributes kept beside an IRI value* under *Merge keeps what it doesn't name*. Verified: the context-broker workflow on the PR reports it `ok`, with 0 failed.

## 2. The updates bridge

- [x] 2.1 `KafkaBridge/lib/ngsildUpdates.js`: an `update` sends every entity through the one batch merge; the selection of entities with value objects, the `/attrs` loop and its `207` handling are removed (design D1–D3). Verified: `npm test` and `npm run lint` in `KafkaBridge` pass, coverage stays at the threshold.
- [x] 2.2 `KafkaBridge/test/testLibNgsildUpdates.js`: the tests of the `/attrs` route are replaced by tests that an entity with an IRI value, a typed value, a language-tagged string or a `valueList` of IRIs is batch merged together with plain entities, and that a refused merge of such an entity is logged as refused with no `/attrs` request. Verified: the tests pass, and fail on the code before 2.1.

## 3. Integration

- [ ] 3.1 CI's Build and the full K8s e2e (every shard the PR selects, including `flink` and `broker`) are green on the PR's head. Verified on the PR's checks.

## Workflow follow-up

- Archive the change after the implementation is merged; #1274 closes with the archive.
