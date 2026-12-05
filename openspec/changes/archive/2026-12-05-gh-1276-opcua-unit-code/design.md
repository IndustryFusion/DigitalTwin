# Design

## Context

See proposal.md for the motivation. The current state that shapes the approach:

- **OPC UA tools.** With Properties followed by default (`opcua/properties`), the `EngineeringUnits` Property of a variable becomes the sub-attribute `opcua:hasEngineeringUnits`. The instances hold the `EUInformation` as a `JsonProperty`, and the shapes constrain it under the variable's property shape. The OWL of the nodeset (`nodeset2owl.py`) holds the same `EUInformation` as the value of the Property node; the KMS packages ship that OWL in `knowledge/` (e.g. `pumps.owl.ttl` holds `kelvin`).
- **Declaring-type shapes.** Since gh-1272, every declaration is validated in the shape of the type that declares it. The unit rule of a declaration therefore belongs in that shape, and it applies to the subtypes through `rdfs:subClassOf`.
- **The broker write path.** Live values reach Scorpio through Batch Merge with a body of only `type`, `datasetId`, `observedAt` and `value`, so Scorpio keeps the model's `unitCode`. The broker contract test asserts exactly that. The other route (IRI or typed values, `POST /attrs` with overwrite) drops it; that is #1274, out of scope.
- **Platform data path.**
  - The Debezium bridge (`KafkaBridge/lib/debeziumBridge.js`, `parseAttributes`) turns every member of an attribute that is not a standard NGSI-LD key into a sub-attribute row: `parentId` is the attribute's id, `name` the member's IRI, the id is `parent\\name\\datasetId` (hashed like all ids). `unitCode` is a standard key, so today it is only copied into the `unitCode` column of the attribute row.
  - `diffAttributes` keys on the row id. A member that disappears is tombstoned, a deleted attribute tombstones its sub-attribute rows, and a deleted entity tombstones all of them.
  - A row without `observedAt` is stamped with the time the bridge emits it (`carryObservedAt`).
  - Live rows come from the MQTT bridge and Core Services. They carry the attribute's id only, no `parentId` and no `unitCode`, so they replace the attribute row in the attributes view and never touch its sub-attribute rows. The Scorpio echo of the merge is suppressed (`kafkaSyncOn`).
  - Core Services writes back only rows with `parentId IS NULL`, merging `type`, `datasetId`, `observedAt` and the value.
  - The `unitCode` column is read only by the TimescaleDB writer, and set to NULL by rule outputs. No validation reads it.
- **shacl2flink.**
  - The attributes view is a top-1 rank per (id, datasetId). A sub-attribute constraint joins the sub-attribute row on `parentId = parent.id` and `entityId` (`attribute_level_context`). `sh:minCount` on a missing sub-attribute and `sh:in` are supported, but only for a nested shape with a value shape of its own (`hasValue`); a nested `[sh:path ngsi-ld:unitCode; …]` is silently skipped today.
  - The SQLite oracle (`create_ngsild_models.py`) builds sub-attribute rows from the model's blank nodes, and reads `unitCode` only into the column.
- **Prior local work.** A local prototype predates the decisions in the issue. It decodes the unit, writes `unitCode`, compiles `sh:hasValue` on `ngsi-ld:unitCode`, and adds an owl2instances case and the shacl2flink case test37. It keeps `opcua:hasEngineeringUnits` and does not touch the attributes view. The implementation reuses its decoding, and adapts its compilation to the rule form below.
- **SemForge SDK.** SemForge already reads and writes unit rules as `[ sh:path ngsild:unitCode ; sh:in ( "CEL" ) ; sh:minCount 1 ]` on the attribute's property shape, with codes matching `^[A-Z0-9]{1,3}$` (`semforge/cooked/units.py`). Its pySHACL crosscheck treats every `.unitCode` divergence as a known gap, because shacl2flink does not compile nested properties without a payload of their own.
- **Recovery.** The attributes table starts at `latest-offset`. A job restarted without its state does not re-read the topic; it gets its rows from the re-snapshot of the broker (shacl2flink/validation-state), and the broker kept the model's `unitCode` through the merges.
- **The compare harness.** `tests/pyshacl-compare` parses the JSON-LD model directly, so `unitCode` is a literal member of the attribute there, and collapses the updates of an attribute instance to the latest one.

## Goals / Non-Goals

**Goals:**
- One unit representation in the data: `unitCode`, a UN/CEFACT common code, required by the shapes in the form SemForge already uses.
- The validation of the unit is stable under live updates without a `unitCode` and depends only on the records, with no new state in the attributes view.
- The same verdicts in pySHACL, in the SQLite batch run and in the streaming job.

**Non-Goals:**
- Fixing the replacing `/attrs` route (#1274).
- Units outside UN/CEFACT and unit conversion.
- Carrying the unit in device messages.
- Units from anywhere but the NGSI-LD model: devices and rules SHALL NOT create a `unitCode` through the streaming job (not yet allowed), so no unsynced unit row exists to write back.

## Decisions

### 1. Decode the common code from `UnitId`

The UN/CEFACT mapping in OPC UA Part 8 encodes the common code in `UnitId`, one ASCII character per byte, most significant first: `KEL` = `0x4B454C` = `4932940`. Decoding needs no unit table.

- **Valid codes.** A code is valid when it has two or three characters from `[A-Z0-9]`, which is UN/CEFACT Recommendation 20's form. Part 8's pseudo code would allow four bytes, but no common code has four characters, so a four-byte `UnitId` is invalid.
- **`-1`.** Part 8's "no unit id available"; it counts as a missing unit id, not an invalid one.
- **Warnings.** Each reason is reported once per run, for three kinds: another namespace, no unit id, invalid unit id.

Alternatives:
- *A lookup table of UN/CEFACT codes.* It would also reject well-formed codes that don't exist, but the table is large to maintain and the encoding is normative. SemForge's catalogue serves the editor; an unknown code there is a warning (`unit-unknown`), not an error.
- *SemForge's `{1,3}` pattern.* It accepts one-character codes, which Recommendation 20 does not define. The stricter rule here yields codes that SemForge accepts too.
- *The `DisplayName` (`K`).* It is no NGSI-LD `unitCode` and is not unique.

### 2. The unit rule in SemForge's form, in the declaring type's shape

The property shape of the variable's attribute gets the nested property shape `[ sh:path ngsi-ld:unitCode ; sh:in ( "<code>" ) ; sh:minCount 1 ]`. It sits where the other sub-attribute constraints of that property sit, in the shape of the declaring type (gh-1272).

- One rule form for both producers: SemForge's unit editor lists the generated rules, and the compiler handles one form.
- A missing `unitCode` is one `MinCount` result in pySHACL. A wrong one is one `In` result. With `sh:hasValue`, a missing unit would also give a second `HasValue` result.

Alternatives:
- *`sh:hasValue` with `sh:maxCount 1`.* The local prototype used it. It gives two results for a missing unit, and it is a second unit-rule form beside SemForge's.
- *A SPARQL constraint.* Slower to compile and to stream, for a single comparison.

### 3. `EngineeringUnits` leave the Properties path

In the Properties path, the `EngineeringUnits` Property of a variable is skipped as a sub-attribute (shapes and instances) and handled by the unit path instead. Every other Property of a variable stays a sub-attribute. `--no-properties` also leaves the unit out, because the unit *is* a Property. That keeps `--no-properties` "the output before Properties were followed" (`opcua/properties`).

- *Alternative:* keep `opcua:hasEngineeringUnits` next to `unitCode`. Rejected by the issue: the full `EUInformation` stays in the knowledge graph, and the entities carry only `unitCode`.
- *Alternative:* produce `unitCode` also under `--no-properties`. That would break the "unchanged output" contract of the option.

### 4. Instance units and redeclared units

**Instance units.** An instance variable's own `EngineeringUnits` win whenever it has them:
- A UN/CEFACT unit becomes its `unitCode`.
- A unit without a code leaves it without one (with the warning).

Only a variable without own units, or with an empty value, takes the unit of the nearest declaration (the unit rule found by walking the type's shapes, as for other rules since gh-1272). A differing or code-less own unit is never replaced by the type's unit, so validation reports it (the issue asks for a violation, not a silent fix).

**Redeclared units.** A subtype that redeclares a variable with another UN/CEFACT unit is an error of the model: every instance of the subtype would violate one of the two rules. The generator therefore fails at build time, naming the subtype, the variable and both codes, rather than leaving it to alerts at runtime.

The public nodesets the build translates (the 21 OPC UA companion specifications of UA-Nodeset 1.05.03 in `translate_default_nodesets.make`, 877 types, 1,416 variables with units) and the nodesets in this repository contain no such redeclaration; one redeclares a unit with the same one. So the error breaks no existing build, and no opt-out is added.

Alternatives:
- *Overwrite the instance's unit with the type's.* That would hide a real inconsistency of the model.
- *Let the subtype's unit replace the base's.* That would break `rdfs:subClassOf`: an instance of the subtype is an instance of the base type, whose rule says `KEL`.
- *Only a warning, and violations at runtime.* The inconsistency is in the model and known at build time; reporting it as alerts on every instance comes too late.
- *An opt-out flag.* No public nodeset needs it today; it can be added when one does.

### 5. `unitCode` is a sub-attribute row

The bridge emits, for an attribute with a `unitCode`, one more row: a sub-attribute under the attribute, named `https://uri.etsi.org/ngsi-ld/unitCode`, with the code as a `Property` value, datasetId `@none`. It is produced by the same `parseAttributes` code as other sub-attributes, so its id, hashing, diffing and tombstones are theirs.

- **Merge semantics for free.** A live update has the attribute row's id and no `parentId`. It replaces the attribute row in the view, and the unit row keeps its own key. The attributes view, its order and its live-only filter stay exactly as they are.
- **No observation time of its own.** `unitCode` has no `observedAt` in NGSI-LD. The row is not given the attribute's: Scorpio stamps the attribute with the time of the last live merge, so a re-snapshot would give the old unit a newer time than a later model update with its original stamps. Nor the attribute's `modifiedAt`, the bridge's usual fallback. Without one, the bridge stamps the row when it emits it (`carryObservedAt`), so the latest emitted unit wins. That relies on the bridge's clock; pods on synchronised clocks keep the order, and a pod whose clock is behind could rank a newer unit below an older one within the skew.
- **Node type.** The unit row is a `Property` with node type `@value` and no value type. The `sh:in` check accepts the code as a plain string, and the SQLite oracle, which drops `xsd:string`, stores the same.
- **Deletes and removals.** A removed `unitCode`, a deleted attribute and a deleted entity drop the row from the after-image, so the bridge tombstones it like any other sub-attribute. Nothing goes stale, and a unit removed only in the broker is seen too.
- **Recovery.** A checkpoint restore keeps the row. A restart without state gets it from the re-snapshot, as the broker kept `unitCode` through the merges.
- **Write-back.** Core Services writes back only top-level rows (`parentId IS NULL`), so a `unitCode` sub-attribute row never reaches the broker as a sub-property; the bridge's own rows are synced anyway. Mapping an unsynced unit row to the parent's `unitCode` member would need a join to the parent row (its name and datasetId) and a merge fragment without a value, which the broker contract does not cover. Unit codes come only through the NGSI-LD model, and rules may not create them (see Non-Goals), so there is nothing to map.
- **The `unitCode` column** stays, filled by the bridge on the attribute row as before: the TimescaleDB writer stores it with the history. Validation does not read it, which the documentation states. Removing it would touch the chart, the generator, the writers and the rule outputs for no gain.
- **SQLite oracle.** It inserts the same sub-attribute row for each attribute of the model with a `unitCode`, with its id built as for other sub-attributes there.

Cost: one more row, and one more view entry, per attribute instance that has a unit, written at import and re-snapshot, not per live value. Only attributes with a unit rule pay the key-to-key join of a sub-attribute constraint.

Alternatives:
- *A second rank ("attribute units") over the rows with a `unitCode`, joined into the attributes view.* Every reader of the view and every attribute pays for it, and it needs its own order and delete handling, which the sub-attribute row gets from existing code. A model load can, as for any mandatory sub-attribute, briefly show the attribute without its unit row: the two rows have different keys in the attributes view and may reach the check in either order, so an alert may be raised and cleared for a moment. The streaming test judges the settled state, like the other suites; a general fix for all mandatory attributes and sub-attributes is a separate feature.
- *Carry the `unitCode` in live rows, or let the broker's echo restore it.* The unit comes from the model only, and the echo is suppressed by design.
- *Give the unit row the attribute's `observedAt`.* Loses a later model change after a re-snapshot (see above).

### 6. Compile the unit rule

The nested shape `[ sh:path ngsi-ld:unitCode ; sh:in (…) ; sh:minCount 1 ]` has no value shape of its own, because `unitCode` is a literal member in NGSI-LD. The compiler of property shapes recognises it and compiles it like a sub-attribute constraint whose value shape carries the `sh:in`: it joins the `unitCode` sub-attribute row under the attribute row and checks its value, for Flink and SQLite. A missing row is a count violation (`CountConstraintComponent`, the name the compiler and `tests/pyshacl-compare` use for pySHACL's MinCount). A value outside the list is an `In` violation. Both name the segment `unitCode`, as pySHACL does.

Since the rule is now validated in streaming, SemForge's crosscheck stops treating `.unitCode` results as a known gap. The prototype's case test37 is rewritten to the `sh:in` form.

`tests/pyshacl-compare` carries the last `unitCode` of an attribute instance over to its later updates when it collapses them, as the broker's merge does. A "model, then live update" fixture then gives pySHACL the same unit as the stream.

## Risks / Trade-offs

- [Clients that read `opcua:hasEngineeringUnits` break.] → No consumer in the repository reads it. The proposal marks the change BREAKING, and the README says where the unit went (`unitCode`, and the knowledge graph for the display name).
- [An instance whose unit differs from its type's now raises violations it did not raise before.] → That is the behaviour the issue asks for. It shows a real inconsistency.
- [A nodeset whose subtype changes a unit no longer builds.] → None of the public nodesets the build translates does so (decision 4). The error names the subtype, the variable and both units, so the model can be fixed.
- [One more row per attribute with a unit in the topic and the view.] → Written at import and re-snapshot only, never per live value. Task 4.3 measures state size and throughput before and after.
- [Consumers of the attributes topic see a new sub-attribute named `ngsi-ld:unitCode`.] → The TimescaleDB writer stores it like other sub-attributes; the proposal names the contract change.
- [Unknown but well-formed codes (e.g. `C97` in the pump example) make SemForge warn `unit-unknown`.] → A warning only; packages still verify and validate.

## Migration Plan

- The KMS example packages are regenerated with the change. `opcua-pumps` then carries `unitCode` and no `opcua:hasEngineeringUnits`.
- The bridge is deployed first. Its next re-snapshot emits the unit rows. A validation job deployed with unit rules before that reports a count violation per attribute until the re-snapshot; the `flink-deploy` of the new shapes is therefore done after the bridge update (and triggers the re-snapshot anyway).
- Rollback: redeploy the previous bridge and job; the unit rows left in the topic are ignored by the old job's shapes, which have no unit rules.
