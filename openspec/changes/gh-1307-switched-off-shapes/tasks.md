# Tasks

## 1. Language server

- [ ] 1.1 Read the switched-off node shapes, property shapes, SPARQL constraints and rules of a loaded package from its shapes graph, with what switched each off (override number, text and `kms.yaml` line, or file and line, own or component); verify with unit tests for an override on a shape, an override with a path, an own statement on a shape and on a property shape, a component's own statement, a SPARQL constraint switched off alone, and a package with nothing switched off
- [ ] 1.2 Mark every response's rows with `switchedOff` on the way out, beside `origin`, for packages with and without components; verify "A component's shape switched off by an override", "A property switched off by an override", "The package's own shape", "A rule switched off", "One SPARQL constraint switched off" and "Nothing switched off" with unit tests over the Shapes view, Constraints by Type (full and summary), the shape page, the type page and the SPARQL workbench
- [ ] 1.3 Add the Switch on request: remove the override (refusing a changed `kms.yaml`) or the own `sh:deactivated true`; refuse a component's statement; verify "Switching on a component's shape", "The override changed in the meantime", "Switching on the package's own shape" and "Switched off by the component itself" with unit tests (the rest of the file unchanged, compared triple by triple)
- [ ] 1.4 Leave switched-off contributions out of the type page's and shape page's effective presence and value; verify "A switched-off minimum count" with a unit test

## 2. VS Code extension

- [ ] 2.1 Shapes view and Constraints by Type: "switched off" in the row, dimmed rows within, tooltip naming what switched it off, **Show what switched it off** and **Switch on** in the context menu; verify "Marked in the Shapes view" with JS unit tests of the tree items
- [ ] 2.2 Shape page, type page and SPARQL workbench: the marker with its link and Switch on, dimmed rows within; verify "Marked on the shape page", "Marked on the type page" and "Following the link" with page tests that render real payloads
- [ ] 2.3 After Switch on the views and pages refresh; verified by 3.1

## 3. Checks

- [ ] 3.1 A VS Code end-to-end test (`semforge-e2e`): in a package built on a component, switch a shape off with an override, see the marker in the Shapes view and on the shape page, follow its link to `kms.yaml`, Switch on, and see the marker gone and the override removed; and the same for a property shape of the package's own shapes
- [ ] 3.2 The SDK's unit suite and the whole VS Code end-to-end suite pass
- [ ] 3.3 Coverage above 80 % of the changed Python and JavaScript, stated in the PR
