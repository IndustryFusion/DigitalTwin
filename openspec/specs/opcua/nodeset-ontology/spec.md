# opcua/nodeset-ontology Specification

## Purpose
Defines what `nodeset2owl.py` records in the ontology of a nodeset about the nodeset's model, and the form in which it writes the values of structures.

## Requirements

### Requirement: The ontology records the version of its model
The ontology `nodeset2owl.py` writes for a nodeset SHALL carry the model's `Version` from the nodeset's `<Model>` element as `owl:versionInfo`, and its `PublicationDate` as `dcterms:issued` with the datatype `xsd:dateTime`. A nodeset whose model declares no version SHALL give an ontology without `owl:versionInfo`, and one without a publication date an ontology without `dcterms:issued`. No fixed version SHALL be written.

#### Scenario: Core nodeset
- **WHEN** the core nodeset of UA-Nodeset 1.05.03 is translated
- **THEN** its ontology `http://opcfoundation.org/UA/` carries `owl:versionInfo "1.05.03"` and the nodeset's publication date as `dcterms:issued`

#### Scenario: No version declared
- **WHEN** a nodeset whose `<Model>` has neither `Version` nor `PublicationDate` is translated
- **THEN** its ontology has neither `owl:versionInfo` nor `dcterms:issued`

### Requirement: The model of the ontology is recorded
Of several `<Model>` elements of a nodeset, the one whose `ModelUri` is the ontology's IRI SHALL be recorded.

#### Scenario: Two models
- **WHEN** a nodeset declares two `<Model>` elements, and its ontology's IRI is the `ModelUri` of the second one
- **THEN** the ontology carries the second one's version and publication date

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
