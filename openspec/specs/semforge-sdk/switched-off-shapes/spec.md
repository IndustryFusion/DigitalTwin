# semforge-sdk/switched-off-shapes Specification

## Purpose
How the SemForge editor shows a shape, a property shape, a SPARQL constraint or
a SPARQL rule that is switched off (`sh:deactivated true`), what switched it
off, and how the author switches it on again.

## Requirements

### Requirement: Switched-off rows are marked
Every row the language server returns that stands for a node shape, a property
shape, a SPARQL constraint or a SPARQL rule declared with `sh:deactivated true`
SHALL carry `switchedOff`, saying that the row itself is switched off. Every row
beneath such a row SHALL carry `switchedOff`, saying that it lies within what
is switched off. This SHALL hold for packages with and without components.
Without anything switched off, rows SHALL be returned unchanged.

#### Scenario: A property switched off
- **WHEN** an override with `shape: ex:CutterShape`, `path: ex:hasCartridge` and `deactivate: true` is declared, and the shape page of `ex:CutterShape` is requested
- **THEN** the attribute row of `ex:hasCartridge` carries `switchedOff` as switched off itself, its constraints carry `switchedOff` as lying within it, and the shape's other attributes carry nothing

#### Scenario: The package's own shape
- **WHEN** a package without components says `ex:FilterShape sh:deactivated true` in its own shapes file, and the Constraints by Type view is requested
- **THEN** the rows of `ex:FilterShape` and of its attributes carry `switchedOff`

#### Scenario: A rule switched off
- **WHEN** an override switches off the node shape of a SPARQL rule held by a component, and the shape page of that shape is requested
- **THEN** the page and each of its SPARQL constraints and rules carry `switchedOff`

#### Scenario: One SPARQL constraint switched off
- **WHEN** a node shape has two SPARQL constraints and only one says `sh:deactivated true`
- **THEN** on the shape page and in the SPARQL workbench only that one carries `switchedOff`

#### Scenario: Nothing switched off
- **WHEN** no shape of the package is switched off
- **THEN** no row carries `switchedOff`

### Requirement: The mark says what switched a row off
`switchedOff` SHALL name what switched the row off. For an override in
`kms.yaml` with `deactivate: true` that matches the shape and path, it SHALL
give the override's number, its text as `semforge component list` shows it, and
the line of `kms.yaml` that declares the overrides. Otherwise it SHALL give the
shapes file and line of the statement, and whether that file belongs to a
component.

#### Scenario: A component's shape switched off by an override
- **WHEN** a package built on the component `example` declares the override `shape: ex:CutterShape, deactivate: true`, and the Shapes view is requested
- **THEN** the row of `ex:CutterShape` carries `switchedOff` naming that override, its number and the line in `kms.yaml`, and no other shape's row carries `switchedOff`

#### Scenario: Switched off in the package's own file
- **WHEN** the package's own shapes file says `ex:FilterShape sh:deactivated true`
- **THEN** the mark names that file and the line of the statement, as not belonging to a component

### Requirement: Switched-off rows are visibly marked
The Shapes view, Constraints by Type, the shape page, the type page and the
SPARQL workbench SHALL show a "switched off" marker on each row that is itself
switched off, and SHALL dim each row that lies within one. The marker, or the
row's tooltip in a tree, SHALL say what switched it off: the override's text,
or the file of the statement.

#### Scenario: Marked in the Shapes view
- **WHEN** the Shapes view shows a switched-off node shape
- **THEN** its row says "switched off" and its tooltip names the override that switched it off

#### Scenario: Marked on the shape page
- **WHEN** the shape page of a switched-off node shape with a SPARQL rule is open
- **THEN** the page header shows the "switched off" marker, and the rule and the attributes are dimmed

#### Scenario: Marked on the type page
- **WHEN** a type page lists an attribute whose property shape is switched off
- **THEN** its row shows the "switched off" marker

### Requirement: What switched a row off is linked
The marker on a page SHALL link to what switched the row off: the line of
`kms.yaml` that declares the override, or the statement in the shapes file.
In a tree, **Show what switched it off** SHALL open the same.

#### Scenario: Following the link
- **WHEN** the user follows the marker's link of a shape switched off by an override
- **THEN** `kms.yaml` opens at its overrides

### Requirement: Switch on removes the override
On a row switched off by an override, the editor SHALL offer **Switch on**. It
SHALL remove that override from `kms.yaml` as `semforge override --drop` does,
and SHALL refuse, writing nothing, when `kms.yaml` no longer declares an
override with that number that switches off that shape or property. After it,
the views and pages SHALL show the row without the marker.

#### Scenario: Switching on a component's shape
- **WHEN** the user runs Switch on on a shape switched off by an override
- **THEN** `kms.yaml` no longer declares that override, its other overrides stay, and the shape's rows carry no `switchedOff`

#### Scenario: The override changed in the meantime
- **WHEN** Switch on names an override number whose entry in `kms.yaml` is no longer that shape's deactivation
- **THEN** nothing is written and the editor says that the overrides changed

### Requirement: Switch on removes the package's own statement
On a row switched off by a statement in the package's own shapes file, the
editor SHALL offer **Switch on**. It SHALL remove `sh:deactivated true` from
that statement and change nothing else in the file.

#### Scenario: Switching on the package's own property shape
- **WHEN** the user runs Switch on on a property shape of the package's own shapes file that says `sh:deactivated true`
- **THEN** the property shape no longer says `sh:deactivated`, and every other triple of the file is unchanged

### Requirement: A component's own statement cannot be switched on
On a row switched off by a statement in a component's file, the editor SHALL
NOT offer Switch on, and the marker SHALL say that the component switches it
off.

#### Scenario: Switched off by the component itself
- **WHEN** a component's own shapes file says `sh:deactivated true` on a shape
- **THEN** its row is marked as switched off by the component, and Switch on is not offered

### Requirement: A switched-off property does not count
On the type page, which adds up what every shape says about an attribute, a
property shape that is switched off, or that belongs to a switched-off node
shape, SHALL NOT count towards the attribute's presence and value, and SHALL
still be listed among the attribute's contributions, marked.

#### Scenario: A switched-off minimum count
- **WHEN** one shape requires `ex:hasFilter` with `sh:minCount 1`, and that property shape is switched off, and no other shape requires it
- **THEN** the type page no longer shows `ex:hasFilter` as required, and lists the switched-off contribution, marked
