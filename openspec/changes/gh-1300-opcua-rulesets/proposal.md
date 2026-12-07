Issue: #1300

# Proposal

## Why

OPC UA companion specifications state rules in prose that no generated shape checks. The most common one is in OPC 10000-8 (Part 8, AnalogItem): the `EURange` Property of an analog variable gives the range, a `Range` with `Low` and `High`, that its value lies in during normal operation. With Properties followed (`opcua/properties`), the OPC UA tools already carry it into the entities: it is the sub-attribute `opcua:hasEURange` of the variable's attribute, a `JsonProperty` holding the `Range` structure. Nothing checks the value against it, so an out-of-range value goes unnoticed.

Such a rule holds for every instance of every type that uses the construct. A shape per type, or one written by hand in each package, is the wrong place for it. It belongs to the companion specification, prepared once and combined with the generated constraints whenever a package for that specification is built.

Three gaps block it today:
- shacl2flink's SPARQL compiler refuses sub-attributes and cannot read a `JsonProperty`.
- A rule whose message names a variable reports only one of an entity's violations, the one whose message sorts last.
- OPC UA writes an unknown `Range` limit as NaN. `nodeset2owl.py` puts it into the JSON as the token `NaN` (or `Infinity`), which is not standard JSON and is refused by strict parsers on the platform.

## What Changes

- **Rule sets.** A companion specification can have a prepared rule set: a hand-written, committed KMS package of SPARQL rules under `semantic-model/opcua/rulesets/<abbreviation>/`, named `uarules-<abbreviation>`. Each rule is one file in the shacl role: one node shape with an embedded `sh:sparql`, `sh:message`, `sh:severity` and `dcterms:source` (the clause of the specification). Every rule has a good and a bad example in the package's examples suite, so a rule set is tested and can be published like any KMS package. CI verifies, tests and packs the rule sets.
- **The core rule set** `uarules-core` (`rulesets/core/`) with its first rule, `EURange`: an attribute's numeric value lies within the `[Low, High]` of its `EURange` sub-attribute, bounds included. The rule targets the attributes that carry an `EURange` (`sh:targetSubjectsOf opcua:hasEURange`), at any depth and of entities of any type, not a list of object types. A missing bound leaves that side open. An empty `EURange`, `Low > High`, a non-numeric value or unreadable JSON is not judged. No unit conversion takes place. Severity warning. Rule sets for DI, Machinery, Pumps and other specifications are later changes.
- **The range an instance carries.** An instance variable's own `EURange` wins. A variable without one, or with an empty one, carries the `EURange` of the nearest declaration (a nested declaration of its parent's type, a declaring parent variable, then its type's hierarchy), as the unit-code change (#1276) does for units. This part touches the same generator code as #1276 and is implemented after it is merged.
- **Catalogue and combination.** A committed catalogue `rulesets/catalog.yaml` maps the namespace URI of each companion specification to its rule set, the rule set's version and the specification versions it supports. `owl2kms.py` takes the rule sets of exactly the companion specifications whose ontologies it packages, combines them with the generated layer, and assembles one format-1 package. Its descriptor records, under `assembledFrom`, each rule set with its version and digest. A new option `--rulesets all|none|<list>` (default `all`) chooses them. A specification without a rule set is skipped with a note.
- **Specification versions.** `nodeset2owl.py` records the nodeset's model version and publication date on the ontology, instead of the fixed `owl:versionInfo 0.1`. `owl2kms.py` compares that version with the rule set's supported versions: another minor version includes the rule set with a warning; another major version leaves it out with a warning.
- **Versioning of rule sets.** A rule set has its own semantic version: MAJOR when a rule's query, target or severity changes or a rule is removed, MINOR when a rule is added, PATCH when only texts change; the rule-set check compares with the main branch. Rules are identified by their shapes' IRIs. A MINOR update can therefore raise new alerts; the SemForge SDK's checked component update lists the rules an update adds and removes.
- **Switching one rule off.** In a package that uses a generated OPC UA package as a component, with the existing override `deactivate: true` on the rule's shape; shacl2flink learns to skip a deactivated shape's SPARQL, which it compiles today. `owl2kms.py` itself only includes or leaves out whole rule sets.
- **shacl2flink, SPARQL compiler.** SPARQL constraints and rules may read a sub-attribute of an attribute and the `JsonProperty` payload (`ngsild:hasJSON`) of an attribute or sub-attribute, and may call the new function `ifn:jsonNumber`, which reads a number from a JSON object by its keys. All of this compiles for SQLite and Flink with the classic method. The ladder method compiles the forms it supports and refuses the others by name.
- **shacl2flink, attributes as focus nodes.** A SPARQL constraint of a shape with `sh:targetSubjectsOf <s>` validates the attributes that carry `<s>`, at any depth: `$this` is the attribute, `?owner ?attribute $this` names it, the alert stays the entity's and the compiled constraint holds no type list. The classic method compiles it; the ladder method and every other form of `$this` are refused by name.
- **shacl2flink, alert text.** For a SPARQL constraint whose `sh:message` names a variable, the alert text joins the messages of all of an entity's violations, distinct and sorted, with `; `. A constraint with a constant message keeps today's text. The ladder method gives the same text as the classic method. The `EURange` rule's text names each attribute out of range with its bounds and not its value, so the alert changes only when the set of violations or their bounds change.
- **pySHACL and SemForge.** The SemForge SDK's tests and shacl2flink's pySHACL comparison evaluate `ifn:jsonNumber` as shacl2flink does, so the rule's examples run on pySHACL with the same verdicts. SemForge reports a result about an attribute (pySHACL's blank focus node) for the entity holding it, once per entity and constraint, as the platform alerts it. Its checked component update refuses a minor update that hides a rule set's major change (`assembledFrom`).
- **Standard JSON.** `nodeset2owl.py` leaves a non-finite number (NaN, ±Infinity) out of the JSON of a structure value, so that an unknown limit is an absent key.

## Capabilities

### New Capabilities
- `opcua/rulesets`: what a prepared rule set is, where it lives, its rules, examples, naming and versioning, the catalogue, how CI checks it, and the core rule set's `EURange` rule.
- `opcua/nodeset-ontology`: what `nodeset2owl.py` records about a nodeset's model (version, publication date), and that structure values are standard JSON.

### Modified Capabilities
- `opcua/kms-packaging`: a generated package holds the rule sets of the companion specifications it contains, chosen with `--rulesets`, checked against the specification versions, and recorded in its descriptor.
- `shacl2flink/sparql-expressions`: sub-attributes, the JSON payload, `ifn:jsonNumber`, the alert text of a constraint whose message names a variable, deactivated shapes, and attributes as focus nodes (`sh:targetSubjectsOf`). The refusal of sub-attributes narrows accordingly.
- `semforge-sdk/components`: a checked update names the rules it adds and removes, and refuses a minor update that hides a rule set's major version.
- `semforge-sdk/test-cases`: tests evaluate the platform's `ifn:jsonNumber`, and a SPARQL result about an attribute is the entity's.

## Impact

- **opcua:** `owl2instances.py` (the inherited `EURange`, after #1276), `nodeset2owl.py` (`lib/nodesetparser.py`), `owl2kms.py` (`lib/kms_package.py`), new `rulesets/` with `catalog.yaml` and `core/`, the example makefiles and their package targets, the README.
- **shacl2flink:** the SPARQL compiler (patterns, functions, the alert statement, deactivated shapes, attribute targets) for SQLite and Flink, both methods, pySHACL comparison, the K8s e2e, documentation of supported forms.
- **SemForge SDK:** component update report and refusal; the function registered for pySHACL in test runs; results and expected constraints of attribute targets mapped to their entities. `owl2kms.py` now needs the SDK (for `semforge assemble`) when it holds rule sets; the opcua packages CI job already installs it.
- **CI:** the opcua packages job builds the rule sets and the generated packages with them; rule sets are verified and tested.
- **Contracts between components:** none of the platform's message formats or topics change. The JSON of structure values loses non-finite numbers, which was not valid JSON before. The KMS package format is unchanged: rule sets are format-1 packages, and generated packages stay format 1. `assembledFrom` already exists.
- **Cost:** the alert text of a constraint with a variable in its message aggregates the messages of all violations. With the job's mini-batching a local benchmark showed no measurable throughput cost (within 3 %); constant-message constraints are unchanged.

## Out of Scope

- Rule sets for DI, Machinery, Pumps and the other companion specifications, and further rules such as `InstrumentRange` or `EUNumberRange`; each is a later change.
- Values that are arrays (`ListProperty`).
- One alert per attribute for SPARQL constraints; overriding a rule's severity.
- Short names in alert texts. The `EURange` alert names attributes by their full IRI. Writing them as short names, e.g. with the package's prefixes, is a follow-up for all alert texts, not only those of rule sets.
- Unit conversion between a value and its range.
- SPARQL performance optimisation.
- `EURange` values with NaN limits sent live (e.g. by the dataservice); the rule reads the range the model gives.
- `nodeset2owl.py`'s fixed `owl:versionIRI`; only `owl:versionInfo` and `dcterms:issued` change.
