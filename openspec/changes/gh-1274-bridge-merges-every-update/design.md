# Design

## Context

See proposal.md for why. Today `KafkaBridge/lib/ngsildUpdates.js` splits an update batch: entities without value objects go to one batch merge, and each entity holding an IRI value, a typed value or a language-tagged string (in `value` or `valueList`) goes to its own `POST /entities/{id}/attrs` with overwrite. The `/attrs` answers have their own refusal logging (a `207` with `notUpdated`, #1211). The broker the platform builds carries the fork's patch for IndustryFusion/ScorpioBroker#8. The contract test reports A1 as removed, and the OPC UA chain test (`test/opcua-chain/stage4b.js`) already relies on merges of value objects succeeding.

## Goals / Non-Goals

**Goals:** one write path for every update; nothing an update doesn't name is lost; the contract pins IRI values in a merge, so a broker image without the patch fails the contract test instead of silently dropping updates.

**Non-Goals:** writing IRI values as VocabProperty (the platform deviation of *IRI values use the standard's form* stays); changing the bridge's create, `noOverwrite` update and upsert paths; any change to the broker.

## Decisions

### D1: Remove the `/attrs` route rather than narrow it

Every update entity goes into the one batch merge, and the split and its `/attrs` loop are removed. The merge already does what the issue expects: it keeps what it doesn't name and adds attributes the entity doesn't have yet.

Alternatives:
- **Split per attribute** (merge the plain attributes, send only value-object attributes through `/attrs`). This still drops the `unitCode` and sub-attributes of the value-object attributes themselves, such as a typed double with a unit, and keeps two paths.
- **Partial attribute update** (`PATCH /entities/{id}/attrs/{attrId}`, clause 5.6.4) per value-object attribute. One request per attribute, a path the contract doesn't cover yet, and its handling of value objects in the broker is untested.
- **Read the stored attribute and re-send it whole through `/attrs`.** A read per update, and a race with concurrent writers.

### D2: No fallback to `/attrs` when a merge is refused

A refused merge is logged as refused, as today for every other entity (a `207` with its errors, or another status). Falling back to `/attrs` on `22023` would bring back the data loss of #1274 without anyone noticing, on exactly the brokers that lack the patch. The contract test is where a broker without the patch shows: it fails A1 in `MODE=platform`.

### D3: The `/attrs` refusal logging goes with the route

The bridge's handling of a `207` from `/attrs` (`notUpdated`, #1211) has no caller once the route is gone, so it is removed with its tests. `ngsild.updateProperties` stays in `KafkaBridge/lib/ngsild.js`: that module is the bridge's client of the broker's API, with its own tests, and keeps the broker's operations whether or not the updates bridge calls them today.

## Risks / Trade-offs

- [A broker without the fork's patch for #8 refuses merges of value objects] → the contract test fails on such an image (A1 with `d.patch`, `MODE=platform`); the platform's build pins the patched commit; the bridge logs every refusal.
- [The poisoned merge of a sub-attribute (stored merge wrapper) on old forks] → the platform's broker is on the fork over upstream 6.0.2, where the contract's *A merge with a sub-attribute keeps notifications working* passes; the new scenario adds an IRI value beside a sub-attribute to that coverage.
- [Rules writing IRI values (state, class values) now take the merge] → covered by the K8s e2e shards that run those rules end to end, and by the new contract scenario.

## Migration Plan

Deploy the bridge image as usual; no data migration. Rollback is the previous bridge image.
