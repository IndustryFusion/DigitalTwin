Issue: #1276

# Proposal

## Why

An OPC UA analog variable states its unit in the Property `EngineeringUnits`, an `EUInformation` structure. The OPC UA tools turn it into the sub-attribute `opcua:hasEngineeringUnits`, which holds the whole structure as a `JsonProperty`.

NGSI-LD has a standard member for the unit: `unitCode`, the UN/CEFACT common code (CIM 009). The `EUInformation`'s `UnitId` encodes that code; for the motor temperature of the Pumps example, `4932940` is `"KEL"`. Yet no entity carries `unitCode` and no shape constrains it. The streaming validation already has a `unitCode` column, but it is always empty. A value in the wrong unit therefore goes unnoticed, and every client must decode the OPC UA structure itself.

## What Changes

- **owl2instances:** an analog variable whose `EngineeringUnits` are a UN/CEFACT unit gives its attribute the NGSI-LD `unitCode` (the common code decoded from `UnitId`). The shape of the declaring type requires exactly that `unitCode`.
- **Units without a code:** a unit outside UN/CEFACT, a missing unit or an invalid `UnitId` gives no `unitCode` and no unit rule. The generator warns once per reason.
- **Inherited units:** an instance variable without its own unit takes the unit of its type's declaration. An instance variable with a unit different from its type's keeps its own `unitCode`, so validation reports it.
- **BREAKING:** the entities and the shapes no longer carry the sub-attribute `opcua:hasEngineeringUnits`. The `EUInformation` stays in the knowledge graph (the OWL of the nodeset), where clients look up the display name and description. Other Properties of a variable remain sub-attributes.
- **KMS package check:** `make kms-packages-check` checks that `opcua-pumps` requires `unitCode` `"KEL"` on `pumps:hasMotorTemperature`, instead of the `opcua:hasEngineeringUnits` it checks today.
- **shacl2flink, compilation:** a unit rule (a `unitCode` with a minimum count and a list of allowed codes, the form the SemForge SDK already writes) compiles like a sub-attribute constraint, on the `unitCode` sub-attribute row, in streaming and in the SQLite batch run. Both agree with pySHACL, and SemForge's crosscheck no longer masks unit divergences as a known gap.
- **Platform data path:** the Debezium bridge emits an attribute's `unitCode` as a sub-attribute row under the attribute, like any other sub-attribute. Live updates touch only the attribute row, so the unit the model gave stays; a removal, an attribute delete or an entity delete tombstones it. The SQLite oracle inserts the same row. Core Services never writes such a row back, so the broker gets no `unitCode` sub-property. The attributes view and its ordering do not change, and the existing `unitCode` column stays as the bridge's copy, unused by the validation.
- **Live updates:** live updates never change the `unitCode`. They merge into the attribute in the broker (as they do today), and the validation keeps the model's unit as above. An attribute whose model has no `unitCode` has no unit constraint.

## Capabilities

### New Capabilities
- `opcua/unit-codes`: how OPC UA EngineeringUnits become the NGSI-LD `unitCode` of an attribute and the unit rule of its shape. Covers decoding, units without a code, inheritance from the type's declaration, and an instance unit that differs from its type's.
- `shacl2flink/unit-codes`: how a required `unitCode` is validated in streaming and in batch, and that the validation keeps the model's `unitCode` across live updates.

### Modified Capabilities
- `opcua/properties`: the `EngineeringUnits` Property of a variable no longer becomes the sub-attribute `opcua:hasEngineeringUnits`; the scenarios that use it as their example change.
- `opcua/kms-packaging`: the package check covers the unit as `unitCode` instead of `opcua:hasEngineeringUnits`.
- `opcua/instance-declaration-shapes`: the scenario on a property of an added variable uses another Property than `EngineeringUnits`.

## Out of Scope

- The route of the ngsild-updates bridge for entities with IRI or typed values replaces attributes and drops their `unitCode`. That is #1274; this change relies only on the merge route that live numeric values take.
- Units outside UN/CEFACT (no NGSI-LD `unitCode` exists for them) and unit conversion.
- Showing units in clients: they read `unitCode`, or look up the `EUInformation` in the knowledge graph.
- Carrying a `unitCode` from devices, or creating one by a rule in the streaming job: unit codes come only through the NGSI-LD model, and live values carry none, by design.
- Follow-up: a generic rule, deployed like a SPARQL rule, that checks for every entity whose attribute carries an `EURange` sub-attribute that the attribute's value lies within that range. `EURange` stays data in the entities.

## Impact

- **`semantic-model/opcua`:**
  - `owl2instances.py`, `lib/utils.py` (unit decoding) and `lib/shacl.py` (unit rule).
  - The handling of the `EngineeringUnits` Property in the Properties path.
  - The test fixtures that hold `opcua:hasEngineeringUnits`.
  - The KMS package check (`Makefile`, `tests/kms-packages`) and the README.
- **`semantic-model/shacl2flink`:**
  - Property-shape compilation (`lib/shacl_properties_to_sql.py`).
  - The SQLite oracle (`create_ngsild_models.py`) and the documentation.
- **`KafkaBridge`:** the Debezium bridge (`lib/debeziumBridge.js`) emits the `unitCode` sub-attribute row.
- **`FlinkOperatorWithCoreServices/CoreServices`:** a test that the write-back (`sql_statements.sql`) ignores a `unitCode` sub-attribute row.
- **`semantic-model/SemForge-SDK`:** its crosscheck stops masking `unitCode` results as a known gap, and its unit reading is checked against the generated rules (same rule form, no format change).
- **`tests/pyshacl-compare`:** it carries a model's `unitCode` over to later updates, as the broker's merge does.
- **Contracts:**
  - Between the OPC UA tools and their clients (instances, shapes, KMS packages): `unitCode` replaces `opcua:hasEngineeringUnits`. That is breaking for a client that read the sub-attribute.
  - Between the broker and the attributes topic: an attribute with a `unitCode` gets one more row, a sub-attribute named `ngsi-ld:unitCode`. A consumer that counts sub-attributes sees it.
  - The broker write path itself does not change.
