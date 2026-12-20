## Context

`kms_deployer/model.py` replaces each entity's `@context` with the package's published context when it declares one; `model_target.import_model` reads which entities exist and, unless it is a dry run, upserts them. The broker (Scorpio) loads every context URL an entity names when it receives it; a context it can't load refuses the entity with `LdContextNotAvailable`, and a batch upsert answers 207 with one such error per entity.

## Decisions

### The broker loads the contexts, by a read that names them

Whether a context can be used is decided where it is used: by the broker. Before the existence read the model import sends, for each distinct context URL, a read of entities of a type no entity has (`GET /ngsi-ld/v1/entities?type=…&limit=1`) with the context in a `Link` header. The broker resolves that context as it does for a write: 200 when it loaded it, 503 `LdContextNotAvailable` when it could not. The read changes nothing. Measured on the platform: an HTML page served with 200, a URL that answers 404 and a Service inside the cluster are each answered 503, a published context 200.

This gives the check the broker's reach, not the deployer's:

| The broker reaches (`scorpio-all-in-one-runner-egress`, helm/charts/scorpio/README.md "Egress") | The deployer's Job reaches |
|---|---|
| addresses outside the cluster (IPv4), through its own proxy settings | everything its namespace allows; it has no egress policy |
| inside the cluster only the ingress, Keycloak, its data stores and the notification targets: a context inside the cluster only by the ingress' external URL | pods and Services directly |
| contexts it has cached | nothing cached |

An installation without internet access serves its contexts where the broker reaches them (#1435); the check follows whatever the broker's network allows, so it needs no setting of its own.

### The reason: the deployer's own load

The broker's answer says only that it could not load the context. To say why, the deployer then loads the URL itself, with its own session: no answer, a status other than 200, not JSON, JSON without an `@context`. When the deployer can load it and the broker could not, the reason is that the broker's network does not reach the address. This load only explains; it never decides.

### Bounded time

Both the broker's read and the deployer's load have `CONTEXT_TIMEOUT` (30 s) per URL. A timeout refuses the import and names the time. The broker loads contexts with its own timeout; ours bounds the wait for its answer.

Alternatives considered:
- *Load the contexts in the deployer only*: its reach differs from the broker's in both directions (table above), so it would accept a Service inside the cluster the broker can't reach, and refuse a context only the broker's proxy reaches.
- *A write with a probe entity*: leaves traces and needs cleaning up; the read does the same without either.
- *Check only the published context*: the entities' own contexts reach the broker in the same way when a package declares none, so all of them are checked.
- *Check at `verify`*: `verify` runs for every target and before the package is read as a model; the model import is where the contexts are known.

### The broker's cache, when a context is fixed after a refusal

The broker keeps the contexts it loaded in a cache (`context`, in its context server's `ContextCache`). Read from its source, with the platform's settings, which set no expiry:

| What the broker got | Cached? | After the context is fixed |
|---|---|---|
| no answer, a status other than 200, a body that is not JSON | no: a failed load is not cached | the next import's check loads it again and passes |
| JSON without `@context` | yes, as unusable | the broker keeps refusing it until its cached copy is deleted (`DELETE /ngsi-ld/v1/jsonldContexts/{id}`) or it restarts |
| a context it loaded | yes, with that content | a changed content at the same URL is not seen until the same |

The scheduled `atcontext.cache.duration` (5 min) only resets the cache's hit counters; it does not expire entries. The check asks the broker, so it refuses exactly as long as the broker would: it never passes a context the broker would still refuse. The chart README names the way out for the second and third row.

### The core context

URLs under `https://uri.etsi.org/ngsi-ld/` are skipped: the broker has the core context built in.

### The refusal

`ContextUnavailable` is reported like a rejected model (`outcome: rejected`, step `import`, exit code 3). Its message names the URL, whose context it is, the reason, and that nothing has been written. Any other error of the broker's read is a broker error, as for the existence read.

## Risks

- One more read per distinct context per import, and on a refusal one load by the deployer: negligible against one read per entity.
- The probe type must never be used by an entity: it is an IRI of the deployer's own.
