Every task comes with unit tests that fail without it; the end-to-end test is the model target's bats file on the platform.

## 1. Loading a context

- [x] 1.1 `Broker.context_problem(url)`: the broker's read with the context in a `Link` header decides; on `LdContextNotAvailable` the deployer's own load gives the reason; both bounded by `CONTEXT_TIMEOUT`. Verified: unit tests against an in-process broker for a context it loads (a read with the token, nothing written), one it can't load explained as an HTML page with 200, a 404, JSON without `@context`, a JSON array, an unreachable address, one only the deployer reaches, a broker and a context that answer too late, and another broker error.

## 2. The model import

- [x] 2.1 The import loads each distinct context of its entities once, without the core context, before the existence read, in a dry run too, and raises `ContextUnavailable` with the URL, the reason and whose context it is. Verified: unit tests for a published context that can't be loaded (dry run and import, nothing read or written), one the entities name, a good one, several entities sharing one, and the core context.
- [x] 2.2 The Job reports the refusal as `rejected` at step `import`. Verified: unit test of a packed package whose published context can't be loaded, dry run and import.

## 3. End to end

- [ ] 3.1 On the platform, a dry run and an import of a model whose context answers 404 are rejected with the URL in the message, and the broker has none of its entities. Verified: `test-kms-deployer-model.bats` in the K8s e2e.
- [ ] 3.2 On the platform, a model whose context is served by a Service inside the cluster is rejected as out of the broker's reach, though the deployer loads it. Verified: the same file.
- [ ] 3.3 The existing tests show a model whose contexts load imports as before. Verified: the same file.
