# Proposal

Issue: #1307

## Why

A package can switch off a shape, or a property of a shape, of one of its
components with an override (`semforge override <shape> --deactivate`, which
writes `sh:deactivated true`). A package's own shapes can say
`sh:deactivated true` too. Validation honours it, because pySHACL skips a
deactivated shape, and so does shacl2flink.

The SemForge editor does not show it. A switched-off shape or property looks
like any other one in every view and page. Nothing says which override switched
it off, and it cannot be switched on again from where it is shown: the author
has to find the override in the Package view, or the statement in the `.ttl`.
An author who wonders why a constraint never fires gets no answer from the
editor. The type page even counts a switched-off property shape towards what
an attribute must be.

## What Changes

- **The language server marks switched-off rows.** Every row it returns that
  stands for a node shape or a property shape with `sh:deactivated true`
  carries `switchedOff`, and so does every row beneath it: the property shapes
  and constraints of a switched-off node shape, the constraints of a
  switched-off property shape, the SPARQL constraints and rules of a
  switched-off node shape. A SPARQL constraint or rule that is itself
  switched off is marked too. The mark says what switched it off: an override
  in `kms.yaml` (its number, its text and its line), or the statement in a
  shapes file (its file and line). It works for packages with and without
  components.
- **A visible marker** where shapes and constraints are listed: the Shapes
  view, Constraints by Type, the shape page (attributes, SPARQL constraints
  and rules), the type page (attributes and rules) and the SPARQL workbench.
  The row that is switched off shows a "switched off" marker; the rows beneath
  it are dimmed. The tooltip or the marker names what switched it off.
- **A link to what switched it off**: the override's line in `kms.yaml`, or
  the statement in the shapes file.
- **Switch on**, offered on a switched-off row:
  - switched off by an override: removes that override from `kms.yaml`, with
    the checks of `semforge override --drop`, and refuses when `kms.yaml` no
    longer declares that override;
  - switched off by the package's own shapes: removes `sh:deactivated true`
    from the statement;
  - switched off in a component's own file: not offered, since a component is
    read-only and no override switches a shape on; the marker says so.
- **What holds on the type page**: a switched-off property shape no longer
  counts towards an attribute's presence and value there; it is listed with
  the marker.

## Capabilities

### New Capabilities
- `semforge-sdk/switched-off-shapes`: how the editor shows switched-off
  shapes, property shapes, SPARQL constraints and rules, what switched them
  off, and how they are switched on again.

### Modified Capabilities
None.

## Impact

- `semantic-model/SemForge-SDK`: the language server (a mark on the way out
  of every request, beside the components' `origin`; a new request to switch
  on; the type page's effective presence and value; the shape page's and the
  SPARQL workbench's checks), the VS Code extension (the trees, the shape,
  type and SPARQL pages), unit tests and a VS Code end-to-end test.
- The overrides themselves (`semforge override`, `kms.yaml`) and the package
  format do not change. No contract between components changes.

## Out of Scope

- Switching off from the editor as a new kind of edit. An override already
  switches off a component's shape or property (`semforge override
  --deactivate`), and the Package view lists and removes overrides.
- Switching on a shape that a component's own file switches off: that needs
  an override that switches on, which the package format does not have.
- Anything on the platform side: deploying the changed package already closes
  the alerts of a switched-off rule (`shacl-resync REPLACE=package`).
- The Main page and test cases: they list what validation reports, and a
  switched-off shape reports nothing.
