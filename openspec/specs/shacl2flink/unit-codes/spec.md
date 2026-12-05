# shacl2flink/unit-codes Specification

## Purpose
Defines how the NGSI-LD `unitCode` of an attribute reaches the validation, as a sub-attribute of the attribute, and how the validation checks the `unitCode` that a shape requires, in the streaming job and in the SQLite batch run.

## Requirements

### Requirement: The unitCode of an attribute is a sub-attribute row
For an attribute with a `unitCode`, the Debezium bridge SHALL also emit a sub-attribute row under the attribute, named `https://uri.etsi.org/ngsi-ld/unitCode`, with the code as value and datasetId `@none`. The row SHALL take no observation time from the broker; the bridge stamps it when it emits it. A change or removal of the `unitCode`, or a delete of its attribute or entity, SHALL update or tombstone the row as for any other sub-attribute.

#### Scenario: An attribute with a unit
- **GIVEN** an entity in the broker whose `hasMotorTemperature` has `unitCode` `"KEL"`
- **WHEN** the bridge emits the entity's attributes
- **THEN** the topic holds the attribute row of `hasMotorTemperature` and a sub-attribute row under it named `unitCode` with value `"KEL"`

#### Scenario: The unit row's time and type
- **GIVEN** the entity above, whose `hasMotorTemperature` has an `observedAt` and a `modifiedAt`
- **WHEN** the bridge emits the unit row
- **THEN** its observation time is the time of emission, and it is a value without a value type

#### Scenario: An attribute without a unit
- **WHEN** the bridge emits an attribute that has no `unitCode`
- **THEN** it emits no `unitCode` sub-attribute row for it

#### Scenario: A unit removed in the broker
- **GIVEN** the entity above
- **WHEN** the `unitCode` of `hasMotorTemperature` is removed in the broker, and the attribute is kept
- **THEN** the bridge emits a tombstone for the `unitCode` sub-attribute row, and the attribute row stays

#### Scenario: A deleted attribute or entity
- **GIVEN** the entity above
- **WHEN** its `hasMotorTemperature`, or the entity, is deleted in the broker
- **THEN** the bridge emits a tombstone for the `unitCode` sub-attribute row as for the attribute

### Requirement: Live updates keep the unit
A live update of an attribute SHALL touch only the attribute row, never its `unitCode` sub-attribute row, so that the attributes view keeps the unit the model gave. The attributes view itself SHALL be unchanged by this change.

#### Scenario: A live value after the model
- **GIVEN** an entity whose model gives `hasMotorTemperature` `unitCode` `"KEL"`
- **WHEN** a live update of `hasMotorTemperature` arrives with a new value and no `unitCode`
- **THEN** the attributes view holds the new value and still the `unitCode` sub-attribute `"KEL"` under it

#### Scenario: A model that changes the unit, whatever its observation time
- **GIVEN** the entity above, after live updates with later observation times than the model's
- **WHEN** the model is written again with `unitCode` `"CEL"` and its original, older observation time
- **THEN** the attributes view holds the `unitCode` sub-attribute `"CEL"`

#### Scenario: A re-snapshot after live updates
- **GIVEN** the entity above with the model's `unitCode` `"KEL"` and live updates merged into the broker
- **WHEN** the validation state is emptied and the broker's attributes are re-snapshot into the topic
- **THEN** the attributes view holds the `unitCode` sub-attribute `"KEL"` again, as the broker kept it

### Requirement: A required unitCode is validated
A nested property shape on `ngsi-ld:unitCode` with a minimum count of one and a list of allowed codes SHALL be compiled as a sub-attribute constraint on the `unitCode` sub-attribute row: per live attribute instance, one count violation without that row, and one violation of the list for a value outside it. The violations SHALL name `unitCode`. The streaming job and the SQLite batch run SHALL report the same violations as the reference SHACL processor.

#### Scenario: The required unit
- **GIVEN** a shape that requires on `hasMotorTemperature` a `unitCode` from (`"KEL"`), and an entity whose `hasMotorTemperature` has `unitCode` `"KEL"`
- **WHEN** the entity is validated
- **THEN** no violation is reported for its `unitCode`

#### Scenario: Another unit
- **GIVEN** the shape above, and an entity whose `hasMotorTemperature` has `unitCode` `"CEL"`
- **WHEN** the entity is validated
- **THEN** one violation of the allowed codes is reported for the `unitCode` of its `hasMotorTemperature`, in the batch run and in the streaming job, as by the reference processor

#### Scenario: No unit
- **GIVEN** the shape above, and an entity whose `hasMotorTemperature` has no `unitCode`
- **WHEN** the entity is validated
- **THEN** one count violation is reported for the `unitCode` of its `hasMotorTemperature`, and none of the allowed codes

#### Scenario: A unit removed, or an attribute re-created without one
- **GIVEN** the shape above, and an entity whose `hasMotorTemperature` has `unitCode` `"KEL"`
- **WHEN** the `unitCode` is removed in the broker, or the attribute or the entity is deleted and created again without `unitCode`, observed at or after the deletion
- **THEN** one count violation is reported for the `unitCode` of its `hasMotorTemperature`

#### Scenario: Instances of an attribute are kept apart
- **GIVEN** the shape above, and an entity with two instances of `hasMotorTemperature` (two datasetIds), only one of which has a `unitCode`
- **WHEN** live updates without `unitCode` arrive for both
- **THEN** one count violation is reported, for the instance without a unit

#### Scenario: An attribute without a unit rule
- **GIVEN** a shape that requires no `unitCode` on `hasSpeed`, and entities whose `hasSpeed` has no `unitCode`, or any `unitCode`
- **WHEN** the entities are validated
- **THEN** no violation is reported for the `unitCode` of `hasSpeed`

#### Scenario: Loading a model settles without an alert
- **GIVEN** the shape above on `hasMotorTemperature`
- **WHEN** a model whose `hasMotorTemperature` has `unitCode` `"KEL"` is loaded
- **THEN** once the load has been processed, no alert for its `unitCode` is open; while it loads, an alert may be raised and cleared for a moment, as for every mandatory sub-attribute, which a general fix outside this change addresses

### Requirement: The SQLite oracle sees the unit as a sub-attribute
The SQLite batch run SHALL insert, for each attribute of a model that carries a `unitCode`, the same `unitCode` sub-attribute row as the bridge does, under the attribute's row.

#### Scenario: The oracle's rows
- **WHEN** the SQLite batch run loads an entity whose `hasMotorTemperature` has `unitCode` `"KEL"`
- **THEN** its attributes hold a sub-attribute row under `hasMotorTemperature` named `unitCode` with value `"KEL"`

### Requirement: The write-back creates no unitCode sub-property
Core Services SHALL NOT write a `unitCode` sub-attribute row back to the broker, so that the broker never holds a sub-property named `unitCode`; the attribute's `unitCode` member stays as the model gave it. Unit codes come only through the NGSI-LD model; rules that create a `unitCode` through the streaming job are not allowed.

#### Scenario: An unsynced unit row
- **WHEN** an unsynced `unitCode` sub-attribute row under `hasMotorTemperature` reaches Core Services
- **THEN** Core Services writes nothing for it to the broker, and the broker's `hasMotorTemperature` keeps its `unitCode` and has no sub-property `unitCode`

### Requirement: The unitCode column
The `unitCode` column of the attributes table SHALL stay, filled by the bridge on the attribute row as before, for the readers that store it with the attribute's history. The validation SHALL NOT read it; the documentation SHALL say that the unit of an attribute is its `unitCode` sub-attribute and that the column is the bridge's copy on the attribute row, which live updates leave empty.

#### Scenario: The documentation names the two
- **WHEN** a reader looks up units in the shacl2flink documentation
- **THEN** it explains that the validation reads the `unitCode` sub-attribute, which live updates keep, and that the `unitCode` column is not used for validation
