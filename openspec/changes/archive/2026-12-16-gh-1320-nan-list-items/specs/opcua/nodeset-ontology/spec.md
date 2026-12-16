## MODIFIED Requirements

### Requirement: Structure values are standard JSON
The JSON that `nodeset2owl.py` writes for the value of a structure SHALL be standard JSON (RFC 8259). A field whose value is a non-finite number (NaN, positive or negative infinity) SHALL be left out of the JSON; the other fields of the structure SHALL be kept. An item of a list whose value is a non-finite number SHALL be written as `null` in its place, so that the indices of the list match the OPC UA array.

#### Scenario: Unknown limit of a range
- **WHEN** a nodeset gives a `Range` value with `Low` NaN and `High` 400
- **THEN** the JSON of the value holds `xsd:High` 400.0 and no `xsd:Low`, and a strict JSON parser reads it

#### Scenario: Both limits infinite
- **WHEN** a `Range` value has `Low` -INF and `High` INF
- **THEN** the JSON holds the `xsd:Range` without `xsd:Low` and `xsd:High`

#### Scenario: A list with an unknown item
- **WHEN** a structure value holds the list `[1.0, NaN, 3.0]`
- **THEN** its JSON holds `[1.0, null, 3.0]`, the item 3.0 keeps index 2, and a strict JSON parser reads it
