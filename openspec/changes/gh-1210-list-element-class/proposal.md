## Why

`sh:class` on the elements of a list attribute (a `ngsild:hasValueList` whose element shape, path `([sh:zeroOrMorePath rdf:rest] rdf:first)`, carries `sh:class`) is accepted by the build but never checked (#1210). A list whose members are of the wrong class raises nothing, where pyshacl reports each such member: a missed violation, not a refusal. The repository's own fixture `kms-constraints/test34` declares two such shapes, and goes unnoticed only because its model holds valid lists alone. No requirement covers `sh:class` at all yet, also not for a single value.

## What Changes

- **Each element is checked:** for a list attribute whose element shape has `sh:class C`, the validation checks each element of the list against `C`. An element passes when it is an IRI that is an instance of `C` or of a subclass of `C` in the knowledge, as for a single value.
- **An element fails** when it is a literal, or an IRI that is not such an instance. Its attribute raises `ClassConstraintComponent(<path>)` with the attribute's path, once per attribute instance.
- **An empty list** raises nothing.
- **Both engines:** the streaming validation (Flink) and the offline run (SQLite) report the same, and the same as pyshacl.
- **The single value:** the requirement on `sh:class` for a single value with subclasses (#1150, #1151) is recorded as it is today. No behaviour change there.

## Capabilities

### New Capabilities
- `shacl2flink/class-constraints`: what `sh:class` requires of a single value and of each element of a list, with subclasses from the knowledge, and the alert it raises.

### Modified Capabilities

## Impact

- `semantic-model/shacl2flink/lib/shacl_properties_to_sql.py` and `lib/shape_rows.py`: read `sh:class` from the element shape, and a check that unnests the list's elements and looks each up in the class members.
- The shape rows' SPARQL and its walk mirror (`sparql_get_all_properties`, `shape_rows`), which stay in parity.
- Tests: `kms-constraints/test34` gains wrong-class and literal elements; unit tests of the element extraction and the generated SQL; a Flink e2e case.
- No change to the data pipeline: a list stays one attribute row holding the list as JSON text.
