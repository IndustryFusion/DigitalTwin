## 1. Tests first (fail on main)

- [ ] 1.1 A new `kms-constraints` case with the scenarios of the spec: a Property for a list shape, a ListProperty for a string shape without `sh:nodeKind`, a forbidden JsonProperty (`sh:maxCount 0`), a wrong kind without a count, a JsonProperty for an `sh:or` of a string and a list, and the valid kinds. Expected results from pyshacl. Verified: the wrong-kind cases fail on main.
- [ ] 1.2 `tests/test_shape_rows.py`: the value shape's counts, on `?innerProp` and on a branch, in both the SPARQL rows and the walk. Verified: fails on main.
- [ ] 1.3 A unit test pins the generated kind-count check and the kind guard, for SQLite and for Flink.
- [ ] 1.4 The pyshacl comparison (`tests/pyshacl-compare`) runs over the new case without an expected divergence.

## 2. The check

- [ ] 2.1 Read `?valueMinCount`/`?valueMaxCount` in `sparql_get_all_properties` and in `shape_rows`, and add the two constraint-table columns in `lib/utils.py` (D1).
- [ ] 2.2 The kind-count check in the property statement, and the build warning for a `sh:minCount` above 1 on a value shape (D1).
- [ ] 2.3 The kind guard on the value checks; the node-kind check drops its attribute-type arm (D2).
- [ ] 2.4 Register the count row as a leaf of its branch, so connectives see it (D3). Verified: the `sh:or` case of 1.1.
- [ ] 2.5 Update the expected results of existing cases whose wrong-kind alerts change name (D4). Each change is checked against pyshacl.

## 3. Flink

- [ ] 3.1 `EXPLAIN` every validation statement of the e2e KMS with Flink 1.20.4. Verified: all plan.
- [ ] 3.2 A Flink e2e case: a Property given for a list shape raises `CountConstraintComponent`, and a ListProperty does not. Verified: passes in the flink shard.

## 4. Docs

- [ ] 4.1 `docs/supported-features.md`: counts on a value shape require the attribute's kind; the value checks judge only an attribute of that kind.
