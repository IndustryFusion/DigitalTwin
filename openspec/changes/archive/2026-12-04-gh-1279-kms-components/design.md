# Design

## Context

A package (contracts/kms-package) is standalone: every file it needs is inside
it. A generated package, the OPC UA chain's (`opcua/kms-packaging`), is
rebuilt in CI and never committed, so rules written into it do not survive
the next build. What is needed is a package that names another as its base and
adds to it, and whose base can be replaced without touching the additions.

## Goals / Non-Goals

Goals: a package built on other packages; their content read-only; additions
and replacements of their constraints kept apart from them; one plain package
for every consumer; a replacement of a component that is checked against what
the package added.

Non-goals: components fetched by URL; components of components; the SemForge
editor's handling of components (its own change).

## Decisions

### D1 — A component is a vendored archive, pinned by its digest

Each component is the `.kms.zip` of a format 1 package, inside the package
(`components/`), declared with name, version and package digest. The package
stays standalone and is verified offline, as the format requires; the digest
is the identity the format already defines for a version.

- *Alternative:* a git submodule. Rejected: a generated package is never
  committed, so there is no commit to point at, and a checkout is not a
  verifiable unit.
- *Alternative:* a URL, fetched. Rejected for now: verification would need the
  network. It can be added later as another `source` beside the digest.

### D2 — Read-only, by construction

A component is verified once per digest and extracted to
`.semforge/components/<name>-<digest>/`, its files made read-only. The loader
reads its documents before the package's own; what the package says is the
union. Writes refuse a component's file (the cooked edits name it). The
package's own roles stay required, so anything new is written there.

### D3 — Overrides on a copy of the text

An override names shape, path (or chain) and constraint, the identity a
constraint has everywhere in the SDK. The OPC UA tools write property shapes
as blank nodes, which nothing outside their document can name, so nothing
finer is possible. Overrides are applied to a copy of the component's text
(`<name>-<digest>+<overrides>/`), with the edit functions the editor uses, not
to the parsed graph: the graph, everything that reads the files, and the
assembled package then agree. A path naming only an attribute reaches its
property shape or its NGSI-LD value layers, never a nested property of another
path, which in the OPC UA shapes is another attribute's property.

- *Alternative:* overrides on the graph only. Rejected: views and edits read
  the text and would show the component's value.

### D4 — Consumers read the assembled form

shacl2flink, the dataservice and the bridges keep reading format 1.
`semforge assemble` writes the package and its components as one plain
package: their files with overrides applied, one model document (the entities
of the same id joined, as a broker creates an entity once), one context (the
package's after the components' it does not name, each URL once, since a
JSON-LD processor refuses a context included twice). shacl2flink fetches the
context the entities name, so the context can also be written inline for a
package whose context is not published yet.

shacl2flink builds a package with components itself: `make build` runs
`semforge assemble` into its merge directory and builds from the result, with
the context inline unless the package declares `assemble: {context: published}`
(its own context is often not published while it is being built). The SDK is
needed for that step only; a package without components builds as before.

- *Alternative:* shacl2flink resolves components on its own. Rejected: it
  would duplicate the application of overrides, the subtlest part, and the two
  would drift.
- *Alternative:* shacl2flink refuses a package with components and the
  pipeline assembles. Rejected: every deployment would need the extra step.

### D5 — Versions: update, downgrade, switch

A component is replaced by `update` only with a newer patch or minor version
of the same package. The same version with other content is a package that
should have been given a new version, so it is refused. An older version is
taken only when asked for (`--downgrade`). Another major version is a new
model, not an update: a package holds one major of a model at a time (a
second is refused by `add`), and moving to another is one deliberate step,
`switch`, checked the same way.

### D6 — The package's own layer decides whether a replacement is taken

Before anything is written, the new version is compared with the old one for
what the package itself relies on: its overrides (still matching? the
replaced value unchanged?), its references, the IRIs its SPARQL rules name,
the entities it extends. Anything that breaks refuses the replacement with
the report; `--force` takes it anyway. Once taken, the examples run before
and after, and those that fail only after are listed.

### D7 — Coverage counts the package's own constraints

A component is tested where it is published; a generated OPC UA package has
no examples at all and would hold every package built on it at a few percent.

## Risks / Trade-offs

- A component's knowledge can be large (the OPC UA pumps knowledge is about
  25 MB): it is parsed once per digest into the graph cache.
- Overrides on blank-node property shapes are addressed by path; two property
  shapes of one node shape with the same path both receive an override.
