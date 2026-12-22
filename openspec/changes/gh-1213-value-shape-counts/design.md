# Design

## Context

- **The rows:** `sparql_get_all_properties` (and its walk mirror `shape_rows.property_rows`) yields one row per value shape (`?innerProp`, path `?valuepath` in `hasValue`/`hasValueList`/`hasJSON`) or per branch below it (`?innerclause`). Its `?mincount`/`?maxcount` are the counts of the attribute's own shape (`?clause`). The value shape's counts are never read.
- **The kind:** `?valuepath` already sets the row's `attributeType` (Property, ListProperty, JsonProperty) and its `propertyNodetype` (`@list`, `@json`, or from `sh:nodeKind`).
- **The only comparison** of the attribute's type with that kind is in `sql_check_property_nodeType`: `nodeType <> propertyNodetype OR attr_typ <> attributeType`. That check is skipped when the row has no node kind (`propertyNodetype` is `'null'` or `'@datatype'`).
  - So a value shape with only `sh:datatype` never compares the kind (the missed case of the proposal).
  - And a shape with `sh:nodeKind` reports a wrong kind as `NodeKindConstraintComponent`, even without a count.
- **The other value checks** (`DatatypeConstraintComponent` and the rest) read the value whatever the attribute's kind. A Property given to a list shape also gets a datatype verdict on its scalar.
- **The constraint table** is generated with each package from `lib/utils.py`'s column list, and the offline and the streaming run share it.

## Goals / Non-Goals

**Goals:**
- A count on a value shape is compiled, and a wrong-kind attribute is reported as SHACL reports it, on both engines.
- The value checks hold on another kind, so that only the count reports the mismatch.

**Non-Goals:**
- Relationships (`ngsild:hasObject`) and `ngsild:hasObjectList`: their kind is checked by the relationship checks, and their counts are not part of #1213.
- Counts above 1 on a value shape beyond what D1 says: an NGSI-LD attribute instance carries one value.

## Decisions

### D1: Two columns, one check per instance

The rows gain `?valueMinCount`/`?valueMaxCount` from `?innerProp sh:minCount`/`sh:maxCount`. Inside a connective, `?innerclause`'s counts are read too, the branch's counts first, as the other value parameters are read. The constraint table gains `valueMinCount`/`valueMaxCount` (INTEGER).

A new check in the property statement, beside the node-kind check, reads from `A1`. An attribute instance violates it when it is live and either:
- `valueMinCount >= 1` and `attr_typ <> attributeType`, or
- `valueMaxCount = 0` and `attr_typ = attributeType`.

It raises `CountConstraintComponent(<parentPath><printPath>)`, the form the per-instance value checks use. A `valueMinCount` above 1 can never be met by an attribute instance. The build warns about it and compiles it as `>= 1` would, rather than raising an alert on every instance.

*Alternative rejected:* one boolean "kind required" column. It cannot express `sh:maxCount 0`, and it hides which count the alert stands for.

### D2: The kind guards the value checks

Every value check of the property statement gets the guard `attributeType IS NULL OR attr_typ = attributeType`. This covers datatype, ranges, length, pattern, `sh:in`, `sh:hasValue`, class, list elements and node kind. The node-kind check drops its `attr_typ <> attributeType` arm and keeps the node-type comparison for an attribute of the right kind.
- The guard reads columns `A1` already carries (`attr_typ`, `attributeType`).
- Only the new `valueMinCount`/`valueMaxCount` widen `A1`. Flink keeps one deduplication per column set the checks read, so the two columns go into `A1`'s one projection, not a second one.

### D3: Connectives take the count as a leaf

The connective verdicts (`sh:or`, `sh:and`, `sh:xone`, `sh:not`) are built from the leaf verdicts of their branches' constraint rows (`clause_nodes`). The count row of D1 is registered as one more leaf of its branch, like the other checks of that row. A JsonProperty given to an `sh:or` of a Property shape and a ListProperty shape then fails both branches, and the `sh:or` raises its alert. With D2, the branch's datatype check no longer passes it vacuously and alone.

### D4: Behaviour change, recorded

A wrong-kind attribute changes from `NodeKindConstraintComponent` (plus `DatatypeConstraintComponent` for a scalar on a list shape) to `CountConstraintComponent`. Without a count, it changes to no alert, as in SHACL. Before `spec-approved`, the packages in use are compiled read-only, to see which alerts this would change.

## Risks / Trade-offs

- **[Alerts change name]** → Alerta closes the old event and opens the new one on the next deployment. The resync (`alert-resync`) covers it as for any changed shape.
- **[A shape relied on NodeKind to report a wrong kind without a count]** → It now raises nothing, as SHACL says. A shape that wants a kind enforced gives the value shape `sh:minCount 1`, as every value shape of `kms/default` does.
- **[Flink plan size]** → One more SELECT in the property statement's UNION ALL, over the same `A1`. Verified with `EXPLAIN` (tasks 3.1).
