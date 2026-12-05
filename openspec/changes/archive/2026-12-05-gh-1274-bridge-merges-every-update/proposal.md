# Proposal

Issue: #1274

## Why

The updates bridge writes most updates with a batch merge, which keeps what an update doesn't name. An entity with an IRI value (`{"@id": …}`), a typed value or a language-tagged string goes another way: through `POST /entities/{id}/attrs` with overwrite. That route replaces each named attribute as a whole, so an update that names only `value` and `observedAt` drops the attribute's `unitCode` and its sub-attributes. The same update keeps them on an entity without such a value.

The route was a workaround for accepted deviation A1 of `contracts/context-broker`: the broker's merge refused value objects with `22023` (#967). The fork's patch for IndustryFusion/ScorpioBroker#8 (IndustryFusion/ScorpioBroker#10) removes A1, for typed values, language-tagged strings and IRI values, in a merge entity and a batch merge alike. The platform's broker carries it: the contract test on `main` reports "A1 removed by the fork patch for IndustryFusion/ScorpioBroker#8". The workaround now only does harm. The OPC UA unit codes (#1276) make it visible, since they rely on the broker keeping `unitCode`.

## What Changes

- **The updates bridge** sends every update through a batch merge. The route through `/attrs`, and its selection of entities with value objects, are removed. An update keeps the `unitCode`, the sub-attributes and the other attributes it doesn't name, whatever values the entity holds.
- **`contracts/context-broker`:**
  - *Merge of typed and language-tagged values* covers IRI values `{"@id": …}` too, and names no bridge workaround any more;
  - *IRI values use the standard's form*: the platform deviation no longer says that the broker stores such values only through `/attrs`;
  - *Merge keeps what it doesn't name* gains a scenario: an attribute's `unitCode` and sub-attribute survive a batch merge of an entity that also holds an IRI value.
- **The contract test** merges an IRI value along with the typed and tagged ones, and checks the new scenario.
- Unchanged: the bridge's batch create, batch update with `noOverwrite` and upsert, the `/attrs` requirement of the broker (the OPC UA instance tool and KMS loading use it), and `contracts/typed-literals`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `contracts/context-broker`: the merge of value objects covers IRI values and names no workaround; the IRI platform deviation no longer depends on `/attrs`; a merge keeps `unitCode` and sub-attributes on an entity holding an IRI value.

## Impact

- `KafkaBridge/lib/ngsildUpdates.js`, and its unit tests in `KafkaBridge/test/testLibNgsildUpdates.js`.
- `test/context-broker/contract.js`.
- The broker image is unchanged. The change needs the fork's patch for IndustryFusion/ScorpioBroker#8, which the platform already builds (`SCORPIO_COMMIT` in `test/build-local-platform.sh`). A deployment on a broker without that patch would see its merges of value objects refused, as the contract already requires the patch.
