Every task comes with unit tests that fail without it; the end-to-end test is the model target's bats file on the platform.

## 1. Loading a context

- [ ] 1.1 `Broker.context_problem(url)`: loads the URL with the deployer's session and returns why it can't be used, or nothing. Verified: unit tests against an in-process server for a good context (also as `text/plain`), an HTML page with 200, a 404, JSON without `@context`, a JSON array, and an unreachable address.

## 2. The model import

- [ ] 2.1 The import loads each distinct context of its entities once, without the core context, before the existence read, in a dry run too, and raises `ContextUnavailable` with the URL, the reason and whose context it is. Verified: unit tests for a published context that can't be loaded (dry run and import, nothing read or written), one the entities name, a good one, several entities sharing one, and the core context.
- [ ] 2.2 The Job reports the refusal as `rejected` at step `import`. Verified: unit test of a packed package whose published context can't be loaded, dry run and import.

## 3. End to end

- [ ] 3.1 On the platform, a dry run and an import of a model whose context can't be loaded are rejected with the URL in the message, and the broker has none of its entities; the existing tests show a model whose contexts load imports as before. Verified: `test-kms-deployer-model.bats` in the K8s e2e.
