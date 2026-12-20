## MODIFIED Requirements

### Requirement: A package with components is compacted from its assembled form
`semforge compact` SHALL assemble a package that declares components, with the context its `assemble` setting names or else the published one, and compact the assembled form. The compacted form SHALL record the package with its components, not the assembled form, as its source in `compactedFrom`. The package itself SHALL NOT be changed.

#### Scenario: Package with components
- **WHEN** `semforge compact line -o deploy/line-0.1.0` is run on a package `line` that declares a component
- **THEN** `deploy/line-0.1.0` verifies, and its `compactedFrom` names the digest of `line`
