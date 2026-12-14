# Design

## Context

`semforge/package/scaffold.py` writes the `ngsild:` setting of a new package from `default_source()`:
`SEMFORGE_NGSILD` when set, else the official URL, pinned by its sha256. A local default is already copied into
the package (`vocabulary/<file>`) and declared relative to it. The unit tests' `conftest.py` sets
`SEMFORGE_NGSILD` to `semantic-model/ontology/ngsild.ttl`, so every unit test creates packages with the complete
local vocabulary and none sees what a user gets. The SDK ships the official vocabulary as
`semforge/package/vocabularies/ngsild-staging-v0.ttl` (package data) and answers its URL from it offline.

## Decisions

### D1. Ship the complete vocabulary with the SDK

`semforge/package/vocabularies/ngsild.ttl` is a byte-for-byte copy of `semantic-model/ontology/ngsild.ttl`, the
file `kms/example` copies, shipped as package data, so an installed SDK has it without a checkout. A unit test
compares the two files, as one already compares `kms/example`'s copy.

Alternatives: read `semantic-model/ontology/ngsild.ttl` from the checkout (an installed SDK has no checkout);
fetch it (the point is to need no network).

### D2. `init` copies it into the package

Without `SEMFORGE_NGSILD`, the scaffold's default source is the shipped complete vocabulary. Its existing local
path copies it into `vocabulary/ngsild.ttl` and declares `source: vocabulary/ngsild.ttl`, as for
`SEMFORGE_NGSILD`. The package is standalone and offline: verifying and testing it fetch nothing.

`default_source()` itself, which also decides the vocabulary of a package that declares none, keeps the official
URL. Changing what an undeclared package means is out of scope, and a test run must not depend on the machine.

Alternatives: pin the complete file by a URL (none is published, see Out of Scope); write it into `knowledge.ttl`
(it is the NGSI-LD vocabulary, not the package's knowledge, and `kms.yaml` has a setting for it).

### D3. A test without the override

`tests/unit/test_scaffold_vocabulary.py` runs `semforge new` with `SEMFORGE_NGSILD` removed and checks the copy, the
setting, `semforge check` (no error) and `semforge test` (no NGSI-LD finding). The getting-started guide's test
(#1330) does the same through the whole guide.

## Conflicts with existing specs

"New packages conform" and "The SDK ships the official NGSI-LD vocabulary" contradict each other today (see the
proposal). This change modifies both so that they agree.

## Risks

- **The repository's vocabulary changes.** The copy in the SDK then differs and the equality test fails, which
  is the point: both are updated together. Packages created earlier keep their own copy.
