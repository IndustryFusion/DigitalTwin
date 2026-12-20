## Context

`kms_deployer/model.py` replaces each entity's `@context` with the package's published context when it declares one; `model_target.import_model` reads which entities exist and, unless it is a dry run, upserts them. The broker (Scorpio) loads every context URL an entity names when it receives it; a context it can't load refuses the entity with `LdContextNotAvailable`, and a batch upsert answers 207 with one such error per entity.

## Decisions

### Load the contexts in the deployer, before the existence read

The deployer loads each distinct context URL once, with its own HTTP session (`Broker.session`, its timeout and the proxy settings of its environment), before it asks the broker anything. A failure raises before any read or write, so a dry run and an import fail at the same point and nothing is written.

Alternatives considered:
- *Ask the broker to validate*: NGSI-LD has no validation-only operation; a write with a probe entity would leave traces and need cleaning up.
- *Check only the published context*: the entities' own contexts reach the broker in the same way when a package declares none, so all of them are loaded.
- *Check at `verify`*: `verify` runs for every target and before the package is read as a model; the model import is where the contexts are known.

### What counts as usable

A context is usable when its URL answers 200 with a JSON object that holds `@context`. The content type is reported but not required: contexts are often served as `text/plain` or `application/json`, which the broker accepts. Redirects are followed, as the broker follows them.

### The core context

URLs under `https://uri.etsi.org/ngsi-ld/` are skipped: the broker has the core context built in, and the build's tests block that host.

### The refusal

`ContextUnavailable` is reported like a rejected model (`outcome: rejected`, step `import`, exit code 3). Its message names the URL, the reason (`not reachable (<error>)`, `HTTP <status> (<type>)`, `not JSON: HTTP 200 with <type>`, `JSON without an "@context" (<type>)`), whose context it is, and that nothing has been written.

## Risks

- A deployer without internet access fails where the broker could still load the context through its own proxy. Both run in the platform's namespace with the same egress; a deployment that differs sets the deployer's proxy variables.
- One more request per distinct context per import: negligible against one read per entity.
