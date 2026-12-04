# Tasks

## 1. Origin and composition

- [x] 1.1 Mark every response of a package with components with `origin` and `extended` (`editor/composed.py`); verify one unit test per scenario of "A component's rows say where they come from"
- [x] 1.2 Compose the model tree and the Main page by entity id, and the Shapes and Knowledge trees and the shape and type pages by IRI, each row keeping its file; verify one unit test per scenario of "Views show the composed package"

## 2. Read-only and additions

- [x] 2.1 Dim component rows through the `semforge-readonly` file decoration with the tooltip, and offer no edit on them; verify the scenarios of "A component's rows are read-only, visibly" (JS unit tests)
- [x] 2.2 Write additions to a component's IRI to the package's own files (fragment, `sh:sparql`, `sh:property` with its prefixes, `rdfs:subClassOf`), offer none on a component's blank node; verify one unit test per scenario of "Additions to a component go to the package's own files"
- [x] 2.3 Add Hide components / Show components with the context keys; verify the scenarios of "Hide components"

## 3. Managing components in the editor

- [x] 3.1 Add the requests and commands Add component…, Update component… (refusal, downgrade and switch after asking, report, Replace anyway), Remove component, Remove override, Assemble into one package…; verify one unit test per scenario of "Components are managed from the Package view", including "Added from a package directory", "A component removed" and "An override removed"

## 4. Responsiveness and roots

- [x] 4.1 Run the slow package-wide views (Shapes, Knowledge, health) on one worker thread; verify "A page answers while the views are computed"
- [x] 4.2 Offer the package's and the components' entity roots; verify the scenarios of "A new entity descends from the package's or a component's root"

## 5. End to end

- [x] 5.1 A VS Code e2e test (`semforge-e2e`) on the test workspace's `kms` package built on the OPC UA pump slice: the composed entity under the component, a dimmed row, an attribute added to the component's entity written to the own model, Hide components, and the package assembled
- [x] 5.2 Coverage above 80 % of the changed Python and JavaScript, stated in the PR
