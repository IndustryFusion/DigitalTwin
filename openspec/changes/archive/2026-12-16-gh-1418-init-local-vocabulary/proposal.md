# Proposal

Issue: #1418

## Why

A package created with `semforge new` or `semforge init` fails its own `semforge check`, and `semforge test` warns
that `ngsild:hasValue` and `ngsild:observedAt` are declared by no NGSI-LD vocabulary. `semforge init` pins the
official vocabulary, `https://industryfusion.github.io/contexts/staging/ontology/v0/ngsild.ttl`. That document
(v0.1) declares only `ngsi-ld:Property` and `ngsi-ld:Relationship`, so every shape of a new package names a path
nothing declares. `kms/example` avoids this with a local copy of the repository's complete vocabulary,
`semantic-model/ontology/ngsild.ttl`.

The approved specs also disagree with each other. "New packages conform" asks for a local vocabulary copied into
the package; "The SDK ships the official NGSI-LD vocabulary" says `semforge init` pins the official URL by default.
The SDK does the latter.

Decision (Marcel, 2026-12-14): a new package carries a local copy of the complete vocabulary, as `kms/example`
does. Publishing a complete vocabulary under a versioned URL is a separate issue, after 1.0.

## What Changes

- The SDK ships the repository's complete NGSI-LD vocabulary, byte for byte, beside the official one it already
  ships. A test keeps it equal to `semantic-model/ontology/ngsild.ttl`.
- `semforge init` and `semforge new` copy it into the new package as `vocabulary/ngsild.ttl` and declare
  `ngsild: {source: vocabulary/ngsild.ttl}`, without network access. `SEMFORGE_NGSILD` still overrides the
  default.
- A new package passes `semforge check` and `semforge test` without findings about NGSI-LD terms, offline.
- The official URL stays shipped and pinned for packages that name it; nothing changes for them.
- The SDK's unit tests stop hiding the default: at least one test runs `semforge new` without the
  `SEMFORGE_NGSILD` override that the unit tests' `conftest.py` sets.

## Capabilities

### Modified Capabilities
- `semforge-sdk/package-tools`: "New packages conform" (the vocabulary a new package carries, and that it passes
  `check`), "The SDK ships the official NGSI-LD vocabulary" (also ships the complete one; `init` no longer pins the
  official URL by default).

## Out of Scope

- Publishing a complete vocabulary under a versioned URL in the contexts repository (an issue after 1.0).
- Packages that declare no `ngsild:` at all: they keep the default they have today.
- Existing packages: nothing is rewritten.

## Impact

- SemForge SDK (`semantic-model/SemForge-SDK`): the scaffold, the shipped vocabularies, tests.
- No contract between components changes: `contracts/kms-package` already allows a local vocabulary, and
  `kms/example` uses one.
