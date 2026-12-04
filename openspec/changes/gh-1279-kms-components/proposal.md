# Proposal

Issue: #1279

## Why

A generated KMS package cannot carry rules of its own. `owl2kms.py` writes the
package of an OPC UA model in CI and it is never committed
(`opcua/kms-packaging`): whatever is added to it is lost with the next
generation, and copying it into a hand-maintained package means merging every
regeneration by hand. The KMS package format keeps packages standalone and
leaves dependencies between packages as planned work (design of
gh-939-kms-package; the design of gh-944-opcua-kms-package leaves packages
that depend on a shared OPC UA package to it).

This change lets a package be built on other packages, its **components**, and
add its own content on top, so that a component can be replaced by a newer
version without touching what the package adds. The SemForge editor's handling
of components follows in its own change.

## What Changes

- **Format 2**: `kms.yaml` declares `components:`, each a vendored
  `<name>-<version>.kms.zip` inside the package, pinned by name, version and
  package digest. The vendored archives are members. A package with components
  declares `format: 2`; consumers of format 1 already refuse it.
- **Components are read-only**: a component is verified and extracted; nothing
  of it is ever written. What a package says is the union of its components'
  graphs and its own. Its own roles stay required.
- **Overrides**: `overrides:` replace, remove or deactivate a component's
  constraint, addressed by node shape, a path or path chain, and the
  constraint. They are applied to a copy of the component's text, so the graph
  and everything read from the files agree. An override that matches nothing
  fails verification.
- **Assembly**: `semforge assemble` writes the package and its components as
  one plain format 1 package, the components' files with overrides applied,
  one model document, one context. shacl2flink builds a package with
  components by assembling it first with the SDK, the context inline unless
  the package says otherwise; a package without components needs no SDK.
- **Managing components** (SemForge SDK): `semforge component add|update|
  switch|list|remove`, `semforge override`, `semforge test --with-components`.
  A component is added from an archive or a package directory.
- **Checked replacement**:
  - `update` takes a newer patch or minor version of the same package only; the
    same version with other content is refused, an older version only with
    `--downgrade`, another major version is refused as a new model;
  - another major is taken by `switch`, one deliberate step; a package holds
    one major of a model at a time;
  - before anything is written, the package's own layer is checked against the
    new version (overrides, references, IRIs its SPARQL rules name, entities it
    extends). Anything that breaks refuses the replacement with a report,
    unless it is forced. Once replaced, the examples run again and what broke
    is listed.
- **Coverage** of a package with components counts its own constraints; the
  components' are tested where they are published.

## Capabilities

### New Capabilities
- `semforge-sdk/components`: the SDK's commands for components and overrides,
  the checked update, switch and downgrade, assembly, tests and coverage of a
  package with components.

### Modified Capabilities
- `contracts/kms-package`: format 2, components, overrides, what a package with
  components says, its members, and its assembled form.

## Impact

- `semantic-model/SemForge-SDK/semforge/package/` (components, overrides,
  assembly, component operations; loader, check, prefixes), `semforge/cli/`,
  the test composition and coverage, and the write guard of the cooked edits.
- `semantic-model/shacl2flink`: `make build` assembles a package with
  components first; `make setup` installs the SemForge SDK; a test target on
  `kms/example`; the shacl2flink and K8s test setups install the SDK with it.
- No change for format 1 packages and their consumers.
