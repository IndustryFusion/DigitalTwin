## 1. Unit decoding and unit rule (OPC UA tools)

- [x] 1.1 Decode a UN/CEFACT common code from `EUInformation`: the namespace, and the `UnitId` as two or three ASCII characters of `[A-Z0-9]`. Classify a unit without a code as another namespace, no unit id (none or `-1`), or invalid unit id (zero, other negatives, four bytes, other characters). Verified by unit tests for `KEL`, `DD`, `C62`, and each kind of reason.
- [x] 1.2 Add the unit rule `[ sh:path ngsi-ld:unitCode ; sh:in ( "<code>" ) ; sh:minCount 1 ]` to the property shape of a declaration with a UN/CEFACT unit, in the declaring type's shape. Warn once per kind of reason. Verified by unit tests: two units of another namespace give one warning; `0`, `-5` and a four-byte id give one warning; `-1` gives one "no unit id" warning; a variable without units gives none. Also verified by the owl2instances case of 1.6.
- [x] 1.3 Leave `EngineeringUnits` out of the Properties path for variables: no `opcua:hasEngineeringUnits` in shapes or instances, every other Property of a variable stays a sub-attribute, and `--no-properties` produces no unit. Verified by unit tests and by the pump case (1.7) holding `pumps:hasKindOfQuantity` but no `opcua:hasEngineeringUnits`.
- [x] 1.4 Give an instance variable its own `EngineeringUnits` when it has them: a UN/CEFACT unit becomes its `unitCode`; one without a code gives none and a warning naming the instance, the variable and the type's required unit. Otherwise give it the unit of the nearest declaration (walking the type's shapes). Verified by unit tests for: own unit, inherited unit, a different unit, an own unit of another namespace under a type in kelvin, and no unit.
- [x] 1.5 Fail the generator with an error when a subtype redeclares a variable with another UN/CEFACT unit than its nearest supertype declaration, naming the subtype, the variable and both codes; a redeclaration with the same unit passes. Verified by unit tests (another unit fails, the same unit passes, the nearest declaration counts across two levels), by an owl2instances case that expects the failure and the message, and by a KMS build of that nodeset that fails.
- [x] 1.6 Add an owl2instances case on a generated nodeset that covers the opcua/unit-codes scenarios. Its expected shapes, instances and pySHACL result cover:
  - a type in kelvin, with an instance without its own unit;
  - an instance in `CEL` (one `In` violation);
  - an instance with a unit of another namespace (one `MinCount` violation);
  - `DD` and `C62`;
  - a variable without a unit.

  Verified by the case's expected files, run by `tests/owl2instances/test.bash`.
- [x] 1.7 Regenerate the expected output of the pump case: `unitCode` `"KEL"` on `pumps:hasMotorTemperature`, no `opcua:hasEngineeringUnits`. Remove the `.nocompare` marker of its shapes, or add a query on `shacl.ttl` for the `KEL` rule. Extend the harness so that a query can run against the nodeset's knowledge graph, and check with it that the pump nodeset still holds the `EngineeringUnits` with `kelvin`. Verified by the owl2instances suite.
- [x] 1.8 Change the declaration-additions fixture, or add one, so that the scenario "A property of an added variable" uses `EURange`, and add "The unit of an added variable". Verified by the owl2instances suite.

## 2. KMS packages and SemForge

- [x] 2.1 Replace `tests/kms-packages/pumps-engineering-units.query` with a check that `opcua-pumps` requires `unitCode` from (`"KEL"`) on `pumps:hasMotorTemperature`, that its model instance carries it, and that its shapes constrain `pumps:hasKindOfQuantity` under `pumps:hasMotorTemperature`. Make `make kms-packages-check` also fail when the shapes, instances or entities mention `opcua:hasEngineeringUnits`. Verified by running the check on three builds:
  - packages built with the change: it passes;
  - a build with `--no-properties`: it fails, naming `opcua-pumps` and the missing `unitCode`;
  - the packages of `main`: it fails, naming `opcua:hasEngineeringUnits`.
- [x] 2.2 Regenerate the example packages with `make kms-packages`. Verified by `make kms-packages-check` and by `semforge verify`/`validate` of each package. `semforge check` may warn `unit-unknown` for `C97`, which is expected and noted in the PR.
- [x] 2.3 SemForge SDK: a test that the generated pump package lists `KEL` as the unit of `pumps:hasMotorTemperature`. Remove the crosscheck's known gap for `.unitCode`. Verified by the SDK's unit tests, and by its crosscheck reporting no unit divergence on the pump package.

## 3. The unit as a sub-attribute (platform and shacl2flink)

- [x] 3.1 Debezium bridge: emit, for an attribute with a `unitCode`, a sub-attribute row under it named `https://uri.etsi.org/ngsi-ld/unitCode` with the code as value, node type value, no value type, datasetId `@none`, and no `observedAt` or `modifiedAt` taken from the broker. Keep the `unitCode` column on the attribute row. Verified by unit tests (`KafkaBridge/test`):
  - an attribute with a unit gives the attribute row and the unit row, with the parent's id as `parentId`;
  - an attribute without a unit gives no unit row;
  - a removed `unitCode`, a deleted attribute and a deleted entity each tombstone the unit row;
  - a changed `unitCode` updates the unit row.
- [x] 3.2 Core Services write-back: keep ignoring sub-attribute rows, so an unsynced `unitCode` sub-attribute row is never written to the broker. Verified by a Core Services test that such a row produces no update.
- [x] 3.3 Compile the nested unit rule (`sh:minCount` and `sh:in` on `ngsi-ld:unitCode`, without a value shape of its own) as a sub-attribute constraint on the `unitCode` sub-attribute row, for Flink and SQLite: a missing row gives a count violation (`CountConstraintComponent`), a value outside the list an `In` violation, both naming `unitCode`. Rewrite test37 to this form. Verified by compiler unit tests, and by test37 with entities in `KEL`, in `CEL`, without a unit, with two datasetIds of which one has no unit, and an attribute without a unit rule. Its expected results equal pySHACL's.
- [x] 3.4 SQLite oracle: insert the `unitCode` sub-attribute row for each attribute of a model with a `unitCode`. Verified by SQLite unit tests of the rows, and by test37 running in the SQLite batch run.
- [x] 3.5 Make `tests/pyshacl-compare` carry the last `unitCode` of an attribute instance over to its later updates when it collapses them. Verified by a fixture "model `KEL`, then a live update without unit" with 0 missed / 0 extra.
- [x] 3.6 Add a streaming test for the shacl2flink/unit-codes scenarios in the shacl2flink e2e (Flink); the SQLite update run (`test37`) gives the same verdicts for those it can express (the required, another and no unit, the live update, the datasetIds), while a unit removed in the broker, the deletes and the observation-time order are checked by the streaming test alone:
  - a live update without `unitCode` keeps the unit row and raises nothing;
  - the model re-written with `CEL` and an older observation time raises one `In` violation;
  - a `unitCode` removed in the broker raises the count violation;
  - an attribute delete and an entity delete, each re-created without a unit and observed after the delete, raise the count violation;
  - loading a model with `KEL` settles without an open unit alert;
  - two datasetIds are kept apart;
  - after the validation state is emptied and the broker re-snapshots, the unit row and the violations are the same.
- [x] 3.7 Run `make test-pyshacl-compare` and `make test-opcua-shapes` with the regenerated packages. Verified by 0 missed / 0 extra and all shapes compiling.

## 4. Documentation and checks

- [x] 4.1 Update the OPC UA README with:
  - a variable's `EngineeringUnits` become its attribute's `unitCode`, in SemForge's rule form;
  - units without a code;
  - inheritance, and a differing instance or subtype unit;
  - where the display name and description are (the knowledge graph);
  - the BREAKING removal of `opcua:hasEngineeringUnits`.

  Update the shacl2flink documentation: the unit is the `unitCode` sub-attribute, live updates keep it, and the `unitCode` column is not used for validation. Verified by reading both against the scenarios.
- [x] 4.2 Run the opcua unit tests with coverage (above 80 % for the changed code), all owl2instances, nodeset2owl, validation and extractIffBindings suites, the shacl2flink unit tests, the KafkaBridge and Core Services tests, `test-kms`, and the SemForge SDK tests. Verified by their results in the PR body.
- [x] 4.3 Measure the validation job's throughput and state size before and after the change: the throughput load of the e2e package (`tests/e2e-kms`) on a local cluster, main against this change, and a variant whose entities carry unit rows; and statically for the public pump package: the generated streaming SQL of both is compared, and the constraint, knowledge and unit rows that change are listed. Verified by the numbers in the PR body; more than 10 % on either is reported in the PR and explained.
