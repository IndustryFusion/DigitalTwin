# Proposal

Issue: #1283

## Why

Since gh-1279-kms-components a KMS package can be built on components
(`semforge-sdk/components`), but only the CLI knows about them. The SemForge
editor shows a package with components as if it were standalone:

- an entity, node shape or class a component defines and the package extends
  shows up twice, or uncomposed;
- nothing tells a component's read-only content from the package's own, and an
  edit on a component's row fails only when it is written;
- components cannot be added, updated, switched or removed, overrides not
  removed and the package not assembled from the editor;
- every package-wide view runs on the one request thread, so on a large
  package (the Pumps companion specification) a page waits several seconds
  behind the Shapes and Knowledge views.

## What Changes

- **Composed views**: every view shows the composed entity, node shape or
  class (what the components say about the IRI and what the package adds), once.
  A row a component wrote is marked with the component it comes from; a row
  composed from both says so.
- **Read-only, visibly**: a component's rows are dimmed and say why; editing
  them is not offered. The package's own rows stay editable.
- **Additions follow RDF**: anything can be added about a component's IRI and
  is written to the package's own files: an attribute to a component's entity
  (a fragment with the same id in the package's own model), a SPARQL rule or a
  property constraint to a component's node shape, a subclass. Nothing is added
  to a component's blank node (an attribute instance, an OPC UA property
  shape); a different value for a component's constraint is an override.
- **Hide components**: a toggle in the title bar of the trees shows only the
  package's own additions.
- **Commands**: Add component…, Update component… (checked; downgrade and
  another major only after asking; the report; Replace anyway), Remove
  component, Remove override, Assemble into one package….
- **Views off the request thread**: package-wide views are computed in worker
  threads, so a page answers while they run.
- **Entity roots**: a new entity can descend from the package's own root or a
  component's.

## Capabilities

### New Capabilities
- `semforge-sdk/components-editor`: how the SemForge editor shows, edits and
  manages a package with components.

### Modified Capabilities
None. The SDK's handling of components (`semforge-sdk/components`) and the
package format (`contracts/kms-package`) do not change.

## Impact

- `semantic-model/SemForge-SDK/semforge/editor/` (composed responses, the
  component requests, worker threads), `semforge/cooked/` (composition of
  trees and pages, additions to a component's IRI, entity roots),
  `vscode/src/` (dimming, Hide components, the component commands, pages),
  `vscode/package.json`, the test harness.
- No change for a package without components.
