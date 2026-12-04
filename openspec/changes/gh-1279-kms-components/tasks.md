# Tasks

## 1. Format 2 and the package check

- [ ] 1.1 Accept `format: 2`, require it for components and overrides, and check `components:` (inside the root, `.kms.zip`, verifies, digest, name and version as pinned, no nesting, unique names); verify one unit test per scenario of "A package is a directory with a descriptor" and "A package may be built on components"
- [ ] 1.2 Make the vendored archives members; verify the scenario "Vendored component" and that a packed package with a component verifies

## 2. Loading a package with components

- [ ] 2.1 Extract each component once per digest to `.semforge/components/`, read-only, and load its documents before the package's own; verify "Union of the shapes" and that an extracted file is not writable
- [ ] 2.2 Refuse a write to a component's file in the cooked edits, naming the component; verify "Write to a component refused"
- [ ] 2.3 Resolve a context a component's model names from the component, also in the examples; verify a model and an example naming the component's published context load offline

## 3. Overrides

- [ ] 3.1 Apply overrides to a copy of each component's text (replace, remove, deactivate a shape or a property shape; attribute or chain; value in the replaced form) and fail the check for one matching nothing; verify one unit test per scenario of "Overrides replace a component's constraint", including "Nested property left alone"
- [ ] 3.2 Add `semforge override` (and `--drop`); verify the scenarios of "Declare an override"

## 4. Managing components

- [ ] 4.1 Add `semforge component add` (archive or package directory, own roles scaffolded, a second major refused); verify the scenarios of "Add a component"
- [ ] 4.2 Add the checked `semforge component update` (`--check`, `--force`, `--downgrade`) and `switch`; verify one unit test per scenario of "Update a component, checked", "The package's own layer is checked against the new version" and "Switch to another major version"
- [ ] 4.3 Add `semforge component list` and `remove`; verify "Listed" and that removal deletes the archive and the extracted trees

## 5. Assembly and consumers

- [ ] 5.1 Implement the assembled form (files per owner, overrides applied, one model with entities of one id joined, merged context, vocabulary, `assembledFrom`, inline context) and `semforge assemble` with `--pack` and `--context` (default from `assemble.context`); verify the scenarios of "The assembled form of a package with components" and "Assembled and packed"
- [ ] 5.2 Let shacl2flink's `make build` assemble a package with components (context inline unless `assemble: {context: published}`), install the SDK in `make setup`, the shacl2flink CI job and the K8s test setup; verify the scenarios of "shacl2flink builds a package with components from its assembled form"
- [ ] 5.3 End to end: a shacl2flink test target building a package built on `kms/example` (component, override, own rule) in CI, and the SQLite cross-check of its assembled form agreeing with SemForge's verdicts

## 6. Tests, coverage and names

- [ ] 6.1 Run the package's examples against the union, add `semforge test --with-components` (report only), and count coverage over the package's own constraints; verify "Components' examples" and "Own coverage"
- [ ] 6.2 Include the components' prefixes after the package's own; verify "Component prefix"
- [ ] 6.3 Document components in the SDK README; coverage of the changed code above 80 %, stated in the PR
