Issue: #1320

# Proposal

## Why

`nodeset2owl.py` writes standard JSON for structure values by leaving non-finite numbers (NaN, ±Infinity) out (#1300). In a structure field that makes an unknown limit an absent key, as specified. In a list it removes the item: `[1.0, NaN, 3.0]` becomes `[1.0, 3.0]`, every later item moves to a lower index, and the list no longer matches the OPC UA array. The spec `opcua/nodeset-ontology` names structure fields only.

## What Changes

- A non-finite item of a list inside a structure value's JSON is written as `null` in its place, so that the indices match the OPC UA array. A non-finite field is still left out.

## Capabilities

### Modified Capabilities
- `opcua/nodeset-ontology`: the list case of "Structure values are standard JSON".

## Out of Scope

- The items of a top-level array value (a variable whose value is an array of numbers), which `nodeset2owl.py` writes as a list of literals, not as JSON.

## Impact

`semantic-model/opcua/lib/nodesetparser.py`. The JSON that generated knowledge holds for a structure value with a non-finite list item changes once (an item more, `null`); no contract between components changes otherwise, since consumers already read the JSON as standard JSON.
