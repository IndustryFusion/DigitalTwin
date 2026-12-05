# semforge-sdk/components-editor Specification

## Purpose
How the SemForge editor shows and edits a KMS package built on components (`semforge-sdk/components`): composed views in which a component's rows are read-only and can be hidden, additions to a component's IRIs written to the package's own files, and the components managed from the Package view.

## Requirements

### Requirement: A component's rows say where they come from
For a package with components (`semforge-sdk/components`), every row the language server returns SHALL carry `origin`, the component's name, when the row comes from a file of a component, and `extended`, the component's name, when the row describes an IRI a component defines and the package's own files also describe. A package without components SHALL get its rows unchanged.

#### Scenario: A component's row
- **WHEN** the Shapes tree of a package built on a component `example` is requested
- **THEN** each row of a node shape defined only by `example` carries `origin: example`

#### Scenario: A row composed from both
- **WHEN** the package's own shapes add a SPARQL rule to a node shape of `example`
- **THEN** that node shape's row carries `extended: example` and no `origin`

#### Scenario: A package without components
- **WHEN** the same request is made for a package without components
- **THEN** no row carries `origin` or `extended`

### Requirement: Views show the composed package
The model tree, the Main page, Shapes, Knowledge, the entity types and the shape and type pages SHALL show one node per entity id, node shape or class, holding what the components and the package's own files say about it. Each row under it SHALL keep the file it comes from.

#### Scenario: An entity extended by the package
- **WHEN** a component's model has entity `urn:cutter:1` and the package's own model has a fragment with id `urn:cutter:1` that adds an attribute
- **THEN** the model tree and the Main page show `urn:cutter:1` once, with the component's attributes and the added one, under the component and under the package

#### Scenario: A shape extended by the package
- **WHEN** the package's own shapes add a property constraint to a component's node shape
- **THEN** the Shapes tree and the shape page show that node shape once, with the component's constraints and the added one

### Requirement: A component's rows are read-only, visibly
A row carrying `origin` SHALL be dimmed in the trees and pages, and its tooltip SHALL name the component and say that it is read-only and that a different constraint value is an override. Edit, rename and delete SHALL NOT be offered on it; opening its page or its file SHALL still be possible. The package's own rows SHALL look and work as in a package without components.

#### Scenario: Dimmed and explained
- **WHEN** the model tree shows an attribute of a component's entity
- **THEN** the row is dimmed and its tooltip names the component and says it is read-only

#### Scenario: No edit offered
- **WHEN** the user opens the context menu of a component's attribute row
- **THEN** no edit, rename or delete is offered, and opening its file is

### Requirement: Additions to a component go to the package's own files
Anything the editor adds about a component's IRI SHALL be written to the package's own files as statements about that IRI: an attribute added to a component's entity as a fragment with the entity's id in the own model; a SPARQL rule or a property constraint added to a component's node shape as `sh:sparql` or `sh:property` of that shape in the own shapes, with the prefixes it needs; a subclass in the own knowledge. The editor SHALL NOT offer an addition to a component's blank node.

#### Scenario: An attribute added to a component's entity
- **WHEN** the user adds an attribute to the component's entity `urn:cutter:1`
- **THEN** the own model holds a fragment with id `urn:cutter:1` and that attribute, and no component file is written

#### Scenario: A rule added to a component's shape
- **WHEN** the user adds a SPARQL constraint to a component's node shape
- **THEN** the own shapes file holds `<shape> sh:sparql [...]` for that shape, and the shape page shows the rule as the package's own after the component's rules, which stay listed, read-only

#### Scenario: Another value for a component's constraint
- **WHEN** the user adds `sh:maxInclusive` to an attribute of a component's node shape whose value already carries `sh:maxInclusive`
- **THEN** the new value is declared as an override in `kms.yaml`, and no property shape is added to the own shapes

#### Scenario: Nothing added to a blank node
- **WHEN** the user opens the context menu of a component's property shape or attribute instance
- **THEN** no addition is offered, and changing a constraint's value is offered as an override

### Requirement: Hide components
The title bar of the model tree, Constraints by Type, Shapes and Knowledge SHALL offer **Hide components** for a package with components, and **Show components** while they are hidden. Hidden, a row carrying `origin` SHALL NOT be shown; a composed node SHALL show the package's own part only.

#### Scenario: Only the package's additions
- **WHEN** the user runs Hide components in the model tree of a package that extends `urn:cutter:1`
- **THEN** the tree shows `urn:cutter:1` with the added attribute only, and no entity only a component defines

#### Scenario: Not offered without components
- **WHEN** a package without components is open, also after one with components
- **THEN** neither Hide components nor Show components is offered, and no row is hidden

### Requirement: Components are managed from the Package view
The Package view SHALL show the components and the overrides of the package, and offer **Add component…** (an archive or a package directory), **Update component…**, **Remove component**, **Remove override** and **Assemble into one package…**. The commands SHALL refuse, check and report as `semforge-sdk/components` requires.

#### Scenario: Added from a package directory
- **WHEN** the user runs Add component… and chooses a package directory
- **THEN** it is packed and vendored under `components/`, and its entities show in the model tree, read-only

#### Scenario: A component removed
- **WHEN** the user runs Remove component on a component
- **THEN** `kms.yaml` no longer declares it, its archive is deleted, and its rows are gone from the views

#### Scenario: An override removed
- **WHEN** the user runs Remove override on an override of a component's `sh:maxInclusive`
- **THEN** `kms.yaml` no longer declares it, and the component's own value applies again

#### Scenario: Update refused with the report
- **WHEN** Update component… is given a newer minor version that breaks one of the package's SPARQL rules
- **THEN** nothing is replaced, the report is shown, and **Replace anyway** is offered

#### Scenario: Another major or an older version only after asking
- **WHEN** Update component… is given another major version, or an older version
- **THEN** a modal asks to switch major, or to downgrade, and nothing is replaced unless the user confirms

#### Scenario: Assembled
- **WHEN** the user runs Assemble into one package… and chooses a directory and the inline context
- **THEN** the assembled package and its `.kms.zip` are written there

### Requirement: A page answers while the views are computed
The slow package-wide views (Shapes, Knowledge, health) SHALL be computed off the language server's request thread, one at a time, so that a request for a page or a tree is answered while they run.

#### Scenario: The Main page is not blocked
- **WHEN** the Shapes and Knowledge views of a large package are being computed and the Main page is requested
- **THEN** the Main page is answered without waiting for them

### Requirement: A new entity descends from the package's or a component's root
When a new entity type is created in a package with components, the editor SHALL offer the package's own entity root and each component's: the root each declares, else the common ancestor of the classes its own shapes target that no root before it covers. A type beneath a component's class SHALL be named in the package's own namespace.

#### Scenario: The component's types offered
- **WHEN** a package with its own root is built on an OPC UA component and the user creates an entity type
- **THEN** both the package's root and the component's root are offered

#### Scenario: A type beneath a component's class
- **WHEN** the user creates the entity type `SpecialFilter` beneath a component's class
- **THEN** the own knowledge declares it, in the namespace of the package's own entity types
