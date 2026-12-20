# semforge-sdk/components Specification

## Purpose
How the SemForge SDK builds a KMS package on other packages: adding a component, updating it within its major version or switching to another one (each checked against the package's own layer), declaring overrides of a component's constraints, and assembling the package into the single format-1 package that shacl2flink and the platform read.

## Requirements

### Requirement: Add a component
`semforge component add <source> [--to <package>]` SHALL vendor `source`, a `.kms.zip` or a package directory (packed first), as a component: verified, copied to `components/<name>-<version>.kms.zip`, declared in `kms.yaml` with its digest, and `format` set to 2. A directory without `kms.yaml` SHALL get one (`name` from the directory, `version: 0.1.0`), and empty own role files where it has none.

#### Scenario: From a package directory
- **WHEN** `semforge component add generated/opcua-pumps --to plant` is run and `generated/opcua-pumps` is a valid package
- **THEN** `plant/components/opcua-pumps-0.1.0.kms.zip` holds it, `plant/kms.yaml` declares it with its digest and `format: 2`, and `plant` verifies

### Requirement: One major of a model in a package
Adding a component whose name the package already has SHALL be refused, with nothing written: of the same major version, naming `semforge component update`; of another major version, saying that one major of a model is in a package at a time and naming `semforge component switch`. A component's identity in a package SHALL be its name and major version, written `<name>@<major>`.

#### Scenario: The same model again
- **WHEN** the package has `example` 1.0.0 and `example-1.0.1.kms.zip` is added
- **THEN** nothing is written and the error names `semforge component update`

#### Scenario: A second major of the same model
- **WHEN** the package has `example` 1.0.0 and `example-2.0.0.kms.zip` is added
- **THEN** nothing is written and the error names `example@1`, `example@2` and `semforge component switch`

### Requirement: Update a component, checked
`semforge component update <name> <source>` SHALL replace component `name` only by a newer patch or minor version of the same package and major line. Before anything is written it SHALL refuse: an archive that does not verify; another package; the same version with other content; an older version, unless `--downgrade` is given; another major version, as a new model, naming `semforge component switch`. With `--downgrade` only an older version of the same major line SHALL be taken.

#### Scenario: Patch that fits
- **WHEN** `example` 1.0.0 is updated to 1.0.1 and nothing of the package's own layer breaks
- **THEN** the component is replaced, `kms.yaml` declares 1.0.1 with its digest, and the old archive is gone

#### Scenario: Same version, other content
- **WHEN** the source is `example` 1.0.0 with another digest than the component's
- **THEN** nothing is replaced and the report says that a changed package needs a new version

#### Scenario: Older version
- **WHEN** `example` 1.0.1 is updated to 1.0.0 without `--downgrade`
- **THEN** nothing is replaced and the report names `--downgrade`; with `--downgrade` it is replaced

#### Scenario: Another major version
- **WHEN** `example` 1.0.0 is updated to 2.0.0
- **THEN** nothing is replaced and the report says that another major version is a new model and names `semforge component switch`

#### Scenario: Another package
- **WHEN** the source is a package named `other`
- **THEN** the update fails and says that a component is replaced by a version of the same package

### Requirement: The package's own layer is checked against the new version
Before a component is replaced, the report SHALL list: the changes in its shapes; each override that matches nothing in the new version, or whose replaced value changed; each reference of the package's own shapes and knowledge to what the old version declared and the new one does not; each IRI a SPARQL query of the package's own names that the new version no longer declares; and each entity the package extends that the new version's model no longer holds.

#### Scenario: Override replacing a changed value
- **WHEN** an override replaces `sh:maxInclusive 100.0` and the new version says `110.0` there
- **THEN** nothing is replaced, and the report says that what the override replaces changed from 100.0 to 110.0

#### Scenario: SPARQL rule naming a removed shape
- **WHEN** a SPARQL query of the package names `ex:CartridgeShape`, which the new version no longer declares
- **THEN** the report names the query's shape and `ex:CartridgeShape`

#### Scenario: Extended entity removed
- **WHEN** the package's own model extends `urn:cutter:1` and the new version's model no longer holds it
- **THEN** the report names `urn:cutter:1`

### Requirement: What breaks refuses the replacement
When anything the check lists, other than the changes in the shapes, breaks, nothing SHALL be replaced unless the replacement is forced (`--force`). `--check` SHALL report without writing. Once replaced, the package's examples SHALL be run, and those that fail only after the replacement SHALL be listed; a published package version SHALL be raised by a patch.

#### Scenario: Refused with the report
- **WHEN** an update finds an extended entity removed
- **THEN** nothing is replaced and the report says why

#### Scenario: Forced
- **WHEN** the same update is run with `--force`
- **THEN** the component is replaced and the report lists what broke, and the examples that fail only since

### Requirement: Switch to another major version
`semforge component switch <name> <source>` SHALL replace component `name` by another major version of the same package, checked as an update is, in one step. A source of the same major line SHALL be refused, naming `semforge component update`.

#### Scenario: Switch
- **WHEN** `example` 1.0.0 is switched to 2.0.0 and nothing breaks
- **THEN** `kms.yaml` declares `example` 2.0.0 and the package verifies

#### Scenario: Same major line
- **WHEN** `example` 1.0.0 is switched to 1.0.1
- **THEN** nothing is replaced and the report says that this is an update

### Requirement: Declare an override
`semforge override <shape> [--path <attribute>] [--constraint <c>] (--value <v> | --remove | --deactivate)` SHALL add an override to `kms.yaml` only when it matches something in the components' shapes, and SHALL print what it replaces; one matching nothing SHALL be refused with nothing written. An override for the same shape, path and constraint SHALL replace the earlier one. `--drop <n>` SHALL remove the override at position `n`.

#### Scenario: Replace a maximum
- **WHEN** `semforge override ex:FilterShape --path ex:hasStrength --constraint sh:maxInclusive --value 120` is run
- **THEN** `kms.yaml` holds the override and the output says it was 100.0

#### Scenario: Matching nothing
- **WHEN** the shape is one no component declares
- **THEN** nothing is written and the error says that the override matches nothing

### Requirement: List and remove components
`semforge component list` SHALL show each component with its version, digest and whether it verifies, and each override with what it replaces. `semforge component remove <name>` SHALL remove the declaration and the vendored archive.

#### Scenario: Listed
- **WHEN** a package has `example` 1.0.0 and one override
- **THEN** the list shows `example 1.0.0`, its digest, `verified`, and the override with the value it replaces

### Requirement: Assemble
`semforge assemble <package> -o <dir>` SHALL write the assembled form of a package; `--pack` SHALL pack it beside the directory as `<name>-<version>.kms.zip`; `--context inline|published` SHALL decide whether the entities carry the context or name the published one, by default as the package's `assemble.context` setting says, else published. A package without components SHALL be written again in the standard layout, its content unchanged. Its help SHALL say that authors do not need it.

#### Scenario: Assembled and packed
- **WHEN** `semforge assemble plant -o out/plant-0.1.0 --pack` is run
- **THEN** `out/plant-0.1.0` verifies as a format 1 package and `out/plant-0.1.0.kms.zip` is its archive

#### Scenario: Context by setting
- **WHEN** `plant/kms.yaml` declares `assemble: {context: inline}` and `semforge assemble plant -o out` is run without `--context`
- **THEN** every entity of `out/model-instance.jsonld` carries the context

#### Scenario: Without components
- **WHEN** `semforge assemble demo -o out` is run on a package without components
- **THEN** `out` verifies, with the same knowledge, shapes and model as `demo`

### Requirement: Tests and coverage of a package with components
A package's examples SHALL be run against the union of its components and its own content, and a context a component's model names SHALL resolve from the component. `semforge test --with-components` SHALL also run each component's examples against the package and report how they behave there, without failing the run. Coverage, and with it publishing, SHALL count the constraints of the package's own shapes only.

#### Scenario: Components' examples
- **WHEN** `semforge test --with-components` is run on a package whose own rules make a component's good example fail
- **THEN** that example is reported, and the exit code is decided by the package's own examples

#### Scenario: Own coverage
- **WHEN** a package with components declares one constraint of its own
- **THEN** coverage counts that constraint and none of the components'

### Requirement: Prefixed names include the components'
The names the SDK writes and shows a package's IRIs by SHALL include the prefixes its components declare, after the package's own.

#### Scenario: Component prefix
- **WHEN** a package with the component `example` names an attribute of `example`'s namespace
- **THEN** it is shown with `example`'s prefix rather than as a full IRI

### Requirement: An update names the rules it adds and removes
The report of `semforge component update` SHALL name each node shape with a SPARQL constraint that the new version declares and the old one does not, as an added rule, and each that the old version declares and the new one does not, as a removed rule. When a rule is added, the report SHALL say that the update may raise alerts of the added rules. Added and removed rules alone SHALL NOT refuse the update.

#### Scenario: A generated package with a new rule
- **WHEN** a component `opcua-pumps` 0.1.0, which holds `uarules-core` 1.0.0, is updated to `opcua-pumps` 0.2.0, which holds `uarules-core` 1.1.0 with the added rule shape `InstrumentRange`
- **THEN** the component is replaced, and the report names `InstrumentRange` as an added rule and says that it may raise new alerts

#### Scenario: A rule removed
- **WHEN** the new version no longer declares a rule shape of the old one
- **THEN** the report names that shape as a removed rule

### Requirement: An update keeps the major versions of what a component was assembled from
When a component was assembled from other packages (`assembledFrom`), `semforge component update` SHALL refuse a new version of the same major line in which one of those packages has another MAJOR version or is missing, naming it, and SHALL say that such a change needs a new major version of the component. `semforge component switch` SHALL take it.

#### Scenario: A rule set's major version inside a minor update
- **WHEN** the component `opcua-pumps` 0.1.0, assembled from `uarules-core` 1.1.0, is updated to `opcua-pumps` 0.2.0, assembled from `uarules-core` 2.0.0
- **THEN** nothing is replaced, and the report names `uarules-core` 2.0.0 and says that a new major version of `opcua-pumps` is needed

#### Scenario: A rule set's minor version
- **WHEN** the same component is updated to `opcua-pumps` 0.2.0, assembled from `uarules-core` 1.2.0
- **THEN** the component is replaced
