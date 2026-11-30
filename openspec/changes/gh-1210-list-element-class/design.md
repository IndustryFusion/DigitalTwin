# Design

## Context

- **Reading the element shape:** a list attribute's element shape is a nested `sh:property` whose `sh:path` is the blank node `([sh:zeroOrMorePath rdf:rest] rdf:first)`. The shape rows read only its `sh:datatype` today (`sparql_get_all_properties`, and its walk mirror `_element_datatypes` in `shape_rows.py`); its `sh:class` is never read.
- **Checking element datatypes:** this works on the serialised list with whole-string regexes (`LIST_ELEMENT_PATTERNS`), without unnesting. That suffices for a datatype, but not for a class, which needs a lookup per element.
- **Storage:** a list is one attribute row whose `attributeValue` is the compact JSON text of its `valueList` (`create_ngsild_models.py`, the bridge's `JSON.stringify`), with `nodeType = '@list'`. An IRI element is the object `{"@id": "<iri>"}`, a literal a JSON scalar or a value object.
- **The single-value class check** (`sql_check_property_iri_base`) looks the value up in `rdf_class_members`: rdf:type joined to the subClassOf closure, plus the direct type. It excludes `@list` rows and would compare the whole JSON text anyway.

## Goals / Non-Goals

**Goals:**
- `sh:class` on list elements is checked per element, with subclasses, on SQLite and on Flink alike.
- The alert matches pyshacl's verdict.
- The single-value behaviour is recorded in a spec unchanged.

**Non-Goals:**
- `ngsild:hasObjectList` (ListRelationship): the data pipeline builds no attributes for it, and the build refuses it today. That stays.
- Other constraints on list elements (`sh:nodeKind`, `sh:in`, …).

## Decisions

### D1: Unnest the list per engine, then reuse the class members

The check unnests the list into one row per element, keeps the elements that are IRIs, and looks each up in `rdf_class_members`, as the single value does.
- **SQLite:** `json_each(attributeValue)`, the element's `@id` read with `json_extract(value, '$."@id"')`.
- **Flink:** `JSON_QUERY(attributeValue, '$[*]' RETURNING ARRAY<STRING>)` with `CROSS JOIN UNNEST`, then `JSON_VALUE(element, '$."@id"')`.

The two forms differ only in a dialect macro (`SQL_DIALECT_…`), as other checks already do.

A failing element is one with no `@id`, which is a literal, or with an `@id` that has no row in `rdf_class_members` for the class. The attribute instance is violated when it has at least one failing element, so the alert is one per instance. An empty list has no element, so it is not violated.

Every statement is planned with Flink 1.20.4's `EXPLAIN` before the push (#1236), since `UNNEST` of a JSON array is new in the compiled SQL.

**Checked while proposing:** Flink 1.20.4's `EXPLAIN` plans this form over upsert-kafka sources: `JSON_QUERY(… RETURNING ARRAY<STRING>)` with `CROSS JOIN UNNEST`, a `LEFT JOIN` to the class members on the element's `@id`, and a `GROUP BY` per attribute instance. The column alias must not be `element`, a reserved word of Flink's grammar.

**Alternatives:**
- **Regexes over the JSON text,** as for datatypes: can't do a lookup per element.
- **A UDF:** a new runtime dependency for one check.
- **A table of list elements written by the bridge:** a pipeline change for a validation detail.

### D2: The same event as a single value

`ClassConstraintComponent(<path>)` with the attribute's path, as for a single value. The alert names the attribute, not the element, since alerts are per attribute instance. Inside an `sh:or`, the check feeds the branch's verdict as other value checks do.

### D3: Extraction parity

`sh:class` on the element shape is added to both the SPARQL of the shape rows and its walk mirror, and the parity test (`test_shape_rows.py`) covers a list with an element class.

## Risks / Trade-offs

- **[`JSON_QUERY … RETURNING ARRAY<STRING>` and `UNNEST` in the streaming plan]** → verified with `EXPLAIN` on Flink 1.20.4 before the push, and by the Flink e2e case. If Flink can't plan it inside the validation's joins, the fallback is a regex per element over `@id` values, which loses the subclass lookup and would have to be decided again.
- **[Large lists]** → one row per element in the check's join, bounded by the list's size; the lists in the platform's models are short.
- **[A list of value objects with a language or type]** → not an IRI, so a failing element, as in SHACL.
