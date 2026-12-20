Issue: #1568

## Why

The model import sends every entity with the package's published context as its `@context` (requirement *Entities name the package's published context*). Nothing loads that URL before the broker does: the dry run only counts the entities to create and update, and `verify` checks the archive. When the URL serves something that is not a JSON-LD context, for example a web site's error page with status 200, the dry run passes and the import then fails at the broker with `LdContextNotAvailable` for every entity, with a message that names neither the URL nor the reason. `semforge init` defaults the published context to `<namespace>context.jsonld`, where nothing is published at first, so a new package runs into this as soon as it is imported.

## What Changes

- Before it reads which entities exist, the model import has the broker load every context URL its entities will carry, by a read that names the context (nothing is written), and refuses when the broker can't load one or doesn't answer within a bounded time. The broker's own network decides: its egress policy, its proxy and its cache.
- The dry run does the same, so it fails where the import would.
- The refusal names the URL, says whether it is the package's published context (`context.published` in `kms.yaml`) or a context the entities name, and gives the reason as the deployer finds it when it loads the URL itself: no answer, a status other than 200, not JSON, JSON without an `@context`, a timeout, or that it loads for the deployer and the broker's network doesn't reach it. It says that nothing has been written. The result's outcome is `rejected`, at step `import`.
- The NGSI-LD core context is the broker's own and is not loaded.

## Out of Scope

- Whether the context declares every term the model uses (`semforge export` checks that where the package is built).
- Vendoring contexts for installations without internet access (#1435).
- The validation target and the package target.

## Impact

- `semantic-model/kms-deployer`: the broker client gets the context check and a load of its own for the reason, each bounded by `CONTEXT_TIMEOUT` (30 s); the model import checks the contexts first; the Job maps the refusal to `rejected`.
- The end-to-end test of the model target on the platform gets a model whose context can't be loaded.
- No contract between components changes. One more read per distinct context; the broker caches the contexts it loaded.
