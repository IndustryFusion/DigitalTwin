## Why

The compiler never reads `sh:minCount`/`sh:maxCount` on a value shape, the property shape whose path is the value of an attribute: `ngsild:hasValue`, `ngsild:hasValueList` or `ngsild:hasJSON` (#1213). It records the value shape's kind (the attribute type it implies), but only the node-kind check compares it, and only when the shape also sets `sh:nodeKind`. An attribute of another kind than its shape asks for is therefore reported wrongly or not at all.

What pyshacl reports and what the offline checks report today, for attributes of the wrong kind:

| Shape | Attribute given | pyshacl | Today |
|---|---|---|---|
| a list (`hasValueList`, `sh:minCount 1`) | a Property | `MinCount` on `hasValueList` | `NodeKind` and `Datatype` |
| a string (`hasValue`, `sh:minCount 1`, `sh:datatype`, no `sh:nodeKind`) | a ListProperty | `MinCount` on `hasValue` | nothing |
| `sh:or` of a string and a list, each with `sh:minCount 1` | a JsonProperty | `Or` | nothing |

The last two are missed violations, not just misnamed ones.

## What Changes

- **A count on a value shape is compiled.** `sh:minCount n` (n ≥ 1) on a value shape requires each instance of the attribute to be of the shape's kind: Property for `hasValue`, ListProperty for `hasValueList`, JsonProperty for `hasJSON`. An instance of another kind raises a `CountConstraintComponent` for that instance. `sh:maxCount 0` forbids the kind: an instance of that kind raises it.
- **The value checks stop on another kind.** Datatype, node kind, class, ranges, length, pattern, `sh:in`, `sh:hasValue` and the list-element checks judge only an instance of the value shape's kind. On another kind they hold, as in SHACL, where such an attribute has no value on that path. A count, if there is one, reports the mismatch.
- **Inside a connective** (`sh:or`, `sh:and`, `sh:xone`, `sh:not`), the count is one more check of its branch: an attribute of neither kind fails every branch of an `sh:or` and raises `OrConstraintComponent`.
- **Without a count on the value shape**, an attribute of another kind raises nothing, as in SHACL. Today it raises `NodeKindConstraintComponent` when the shape sets `sh:nodeKind`.
- **Both engines:** the offline checks (SQLite) and the streaming validation (Flink) report the same, and the same as pyshacl.

## Capabilities

### New Capabilities

### Modified Capabilities
- `shacl2flink/attribute-instances`: adds what a count on a value shape requires of each attribute instance, and that value checks judge only instances of the value shape's kind.

## Impact

- `semantic-model/shacl2flink/lib/shacl_properties_to_sql.py`: reads the value shape's counts in `sparql_get_all_properties`; a new kind-count check in the property statement; the node-kind check drops its attribute-type arm; the value checks are guarded by the kind.
- `lib/shape_rows.py`: its walk mirror, in parity.
- `lib/utils.py`: two constraint-table columns for the value shape's counts. The table is generated with each package, so no chart copy changes.
- Tests: a new `kms-constraints` case with the three cases above and valid ones, and its pyshacl comparison; unit tests of the extraction and the generated SQL.
- Flink: every validation statement of the e2e KMS planned with `EXPLAIN`; a Flink e2e case.
- Behaviour change: a wrong-kind attribute changes from `NodeKindConstraintComponent` (and, for a scalar given to a list shape, `DatatypeConstraintComponent`) to `CountConstraintComponent`. Without a count, it changes to no alert at all.
