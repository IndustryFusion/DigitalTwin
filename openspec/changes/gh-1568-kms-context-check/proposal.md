Issue: #1568

## Why

The model import sends every entity with the package's published context as its `@context` (requirement *Entities name the package's published context*). Nothing loads that URL before the broker does: the dry run only counts the entities to create and update, and `verify` checks the archive. When the URL serves something that is not a JSON-LD context, for example a web site's error page with status 200, the dry run passes and the import then fails at the broker with `LdContextNotAvailable` for every entity, with a message that names neither the URL nor the reason. `semforge init` defaults the published context to `<namespace>context.jsonld`, where nothing is published at first, so a new package runs into this as soon as it is imported.

## What Changes

- Before it reads which entities exist, the model import loads every context URL its entities will carry, as the broker will, and refuses when one can't be used: no answer, a status other than 200, a body that is not JSON, or JSON without an `@context`.
- The dry run does the same, so it fails where the import would.
- The refusal names the URL and the reason, says whether it is the package's published context (`context.published` in `kms.yaml`) or a context the entities name, and that nothing has been written. The result's outcome is `rejected`, at step `import`.
- The NGSI-LD core context is the broker's own and is not loaded.

## Out of Scope

- Whether the context declares every term the model uses (`semforge export` checks that where the package is built).
- Vendoring contexts for installations without internet access (#1435).
- The validation target and the package target.

## Impact

- `semantic-model/kms-deployer`: the broker client gets a context load; the model import checks the contexts first; the Job maps the refusal to `rejected`.
- The end-to-end test of the model target on the platform gets a model whose context can't be loaded.
- No contract between components changes. The deployer's container needs to reach the context URLs, as the broker does.
