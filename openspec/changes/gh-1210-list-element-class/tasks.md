## 1. Tests first (fail on main)

- [ ] 1.1 `kms-constraints/test34`: model entities with a list holding a member of the wrong class, a member of a subclass, a literal member, and an empty list, for both list shapes of the fixture (`hasId` inside `sh:or`, and `ex:hasEvents`). Expected results from pyshacl. Verified: the wrong-class and literal cases fail on main.
- [ ] 1.2 `tests/test_shape_rows.py`: an element shape with `sh:class` yields the class in both the SPARQL rows and the walk. Verified: fails on main.
- [ ] 1.3 A unit test pins the generated check for SQLite and for Flink (the unnesting and the lookup). Verified: passes after 2.x.

## 2. The check

- [ ] 2.1 Read `sh:class` from the element shape in `sparql_get_all_properties` and in `shape_rows` (D3).
- [ ] 2.2 The per-element check of D1, with the dialect macro for the unnesting; violated when an element is no IRI or not a class member; one alert per attribute instance (D2).
- [ ] 2.3 Inside an `sh:or`, the check feeds the branch's verdict as the other value checks do. Verified: the `hasId` cases of 1.1.

## 3. Flink

- [ ] 3.1 `EXPLAIN` every validation statement of the e2e KMS with Flink 1.20.4 (as #1236 describes). Verified: all plan.
- [ ] 3.2 A Flink e2e case: a list with a member of the wrong class raises `ClassConstraintComponent`, and one with subclass members doesn't. Verified: passes in the flink shard.

## 4. Docs

- [ ] 4.1 `docs/supported-features.md`: `sh:class` on list elements is checked, with subclasses; `ngsild:hasObjectList` stays unsupported.
