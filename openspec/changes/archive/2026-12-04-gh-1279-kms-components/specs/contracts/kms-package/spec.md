## MODIFIED Requirements

### Requirement: A package is a directory with a descriptor
A KMS package SHALL be a directory, the package root, holding the descriptor file `kms.yaml`. The descriptor SHALL declare `name` (letters, digits, `.`, `_` and `-`, starting with a letter or digit), `version` (a semantic version `MAJOR.MINOR.PATCH`) and `format`, the integer version of this format: `1`, or `2` for a package that declares components or overrides. A package that declares components or overrides SHALL declare `format: 2`.

#### Scenario: Complete descriptor
- **WHEN** a directory holds the three roles and a `kms.yaml` declaring `name: example`, `version: 1.0.0` and `format: 1`
- **THEN** it is a valid KMS package named `example` at version `1.0.0`

#### Scenario: Descriptor without a version
- **WHEN** `kms.yaml` declares `name` and `format` but no `version`
- **THEN** the package is invalid and the report names the missing `version`

#### Scenario: Components under format 1
- **WHEN** `kms.yaml` declares `format: 1` and a `components:` list
- **THEN** the package is invalid and the report says that components need format 2

### Requirement: The members of a package are defined
The members of a package SHALL be exactly: the descriptor; the local context file, when declared or present as `context.jsonld`; the documents of the three roles; the files of the examples suite; the local NGSI-LD vocabulary file, when declared; the archives its components are vendored as; and `README.md` and `LICENSE` at the root, when present. No file or directory whose name begins with `.` SHALL be a member. Every other file SHALL NOT be a member, whether or not a version control system tracks it.

#### Scenario: Derived file beside the roles
- **WHEN** the package root holds `model-instance.scorpio.jsonld` next to `model-instance.jsonld`
- **THEN** `model-instance.scorpio.jsonld` is not a member

#### Scenario: Tool state
- **WHEN** the package root holds `.semforge/cache/` and `.kms/releases.yaml`
- **THEN** nothing under `.semforge/` or `.kms/` is a member

#### Scenario: Vendored component
- **WHEN** the package declares the component `example` at `components/example-1.0.0.kms.zip`
- **THEN** `components/example-1.0.0.kms.zip` is a member, and the extracted component under `.semforge/` is not

## ADDED Requirements

### Requirement: A package may be built on components
A package of format 2 MAY declare `components:`, a list of entries each with `name`, `version`, `digest` and `source`. `source` SHALL be a relative path to a `.kms.zip` inside the package root, and two entries SHALL NOT have the same name.

#### Scenario: Component outside the package
- **WHEN** `source` is `../components/example-1.0.0.kms.zip`
- **THEN** the package is invalid and the report says that the path leaves the package root

### Requirement: A component is the package its pin names
Each component SHALL be the archive of a valid format 1 package whose package digest is the declared `digest` and whose descriptor declares the declared `name` and `version`. A component SHALL NOT declare components itself. A package whose component breaks any of these SHALL be invalid, and the report SHALL name the component.

#### Scenario: Pinned component
- **WHEN** a package declares `example` 1.0.0 with the digest of `components/example-1.0.0.kms.zip`, which verifies
- **THEN** the package is valid

#### Scenario: Digest other than the pin
- **WHEN** the archive's package digest differs from the declared `digest`
- **THEN** the package is invalid and the report names the component and both digests

#### Scenario: Nested components
- **WHEN** a component's own `kms.yaml` declares components
- **THEN** the package is invalid and the report says that components do not nest

### Requirement: What a package with components says
The content of each role of a package with components SHALL be the union of the graphs of that role of its components and of the package itself. The package's own roles SHALL still be present. A component SHALL be read-only: a tool SHALL NOT write a file of a component, and a write to one SHALL be refused, naming the component.

#### Scenario: Union of the shapes
- **WHEN** a component declares the shape `ex:FilterShape` and the package's own `shacl.ttl` declares `ex:FilterStrengthFloor`
- **THEN** the package's shapes hold both

#### Scenario: Write to a component refused
- **WHEN** an edit would write a shapes file of the component `example`
- **THEN** nothing is written and the error names `example` and says that it is read-only

### Requirement: Overrides replace a component's constraint
A package with components MAY declare `overrides:`, a list of entries each naming a node shape (`shape`) of a component, a `path` (an attribute, or a path chain), a `constraint` (such as `sh:maxInclusive`), and exactly one of: `value` (the replacing value), `remove: true`, or `deactivate: true` (the shape, or with a path its property shape). A replacing value SHALL be written in the form of the value it replaces.

#### Scenario: Replaced value
- **WHEN** an override names `ex:FilterShape`, the path `ex:hasStrength`, `sh:maxInclusive` and `value: 120`, and the component's value layer says `sh:maxInclusive 100.0`
- **THEN** the package's shapes say `sh:maxInclusive 120.0` there and nothing else of the component changes

#### Scenario: Removed and deactivated
- **WHEN** one override removes `sh:minInclusive` from an attribute and another deactivates the shape `ex:CutterShape`
- **THEN** the attribute no longer has `sh:minInclusive` and `ex:CutterShape` is `sh:deactivated true`

### Requirement: Where an override applies
A path naming only an attribute SHALL apply to the attribute's own property shape when it holds the constraint, otherwise to its NGSI-LD value layers that do, and never to a property shape nested under the attribute for another path. A path chain SHALL name the layer exactly.

#### Scenario: Nested property left alone
- **WHEN** an override names the attribute `ex:hasMotorTemperature` and `sh:minCount`, and both the attribute's property shape and a property shape nested under it for `ex:hasKindOfQuantity` hold `sh:minCount`
- **THEN** only the attribute's property shape changes

#### Scenario: Chain
- **WHEN** an override names the chain `ex:hasMotorTemperature`, `ex:hasKindOfQuantity` and `sh:minCount`
- **THEN** only the nested property shape changes

### Requirement: Overrides change a copy, and must match
Overrides SHALL be applied to a copy of the component's text, which is then what the package says; the component's archive SHALL NOT change. An override that matches nothing SHALL make the package invalid, naming the override.

#### Scenario: Archive unchanged
- **WHEN** a package with an override is loaded
- **THEN** the component's archive and its verified extraction hold the component's own value

#### Scenario: Override matching nothing
- **WHEN** an override names a shape that no component declares
- **THEN** the package is invalid and the report names the override

### Requirement: The assembled form of a package with components
A package with components SHALL have an assembled form: a valid format 1 package with the same name and version holding every knowledge and shapes document of the components, overrides applied, and of the package itself; one model document with all their entities, those of one id joined into one; the NGSI-LD vocabulary; and `assembledFrom` in its descriptor, naming the package, each component with its digest, and the overrides. It SHALL NOT hold the examples suite.

#### Scenario: Documents per owner
- **WHEN** the package `plant` with the component `example` is assembled
- **THEN** it holds `shacl/example--shacl.ttl`, `shacl/plant--shacl.ttl`, the knowledge likewise, and one `model-instance.jsonld`

#### Scenario: Assembled package
- **WHEN** a package with the component `example` and one override is assembled
- **THEN** the result verifies as a format 1 package, its shapes say the overridden value, and `assembledFrom` names `example` with its digest

#### Scenario: Entity extended by the package
- **WHEN** the component's model holds `urn:cutter:1` and the package's own model holds an entity `urn:cutter:1` with another attribute
- **THEN** the assembled model holds one entity `urn:cutter:1` with both attributes

### Requirement: The assembled form has one context
The assembled form's local context SHALL be the package's own preceded by the components' contexts it does not name, each context URL named once, or a component's context when the package declares none. Its entities SHALL name the published context, or, when asked for, carry the context inline.

#### Scenario: Context named once
- **WHEN** the package's context and a component's context both name the NGSI-LD core context
- **THEN** the assembled context names it once

#### Scenario: Context inline
- **WHEN** the package is assembled with the context inline
- **THEN** every entity carries the assembled context instead of naming the published URL

### Requirement: shacl2flink builds a package with components from its assembled form
shacl2flink SHALL build a package that declares components by assembling it first with the SemForge SDK (`semforge assemble`) and building from the assembled form, like from any format 1 package. The entities SHALL carry the context inline unless the package declares `assemble: {context: published}` in `kms.yaml`. Building a package without components SHALL NOT need the SDK.

#### Scenario: Package with components
- **WHEN** `make build KMS=<package with components>` is run in `semantic-model/shacl2flink`
- **THEN** the package is assembled and the build completes from the assembled form, its shapes holding the overridden values

#### Scenario: Published context
- **WHEN** the package declares `assemble: {context: published}`
- **THEN** the entities of the assembled form name the published context

#### Scenario: Package without components
- **WHEN** `make build KMS=../kms/example` is run where the SDK is not installed
- **THEN** the build completes without it
