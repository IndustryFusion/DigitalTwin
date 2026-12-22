Issue: #1565

## Why

About 140 Markdown files describe the platform: component READMEs, `wiki/`, the SemForge and OPC UA guides, the specifications, and XANA in its own repository. There is no entry point and no order, and nothing notices a link that leads nowhere. A 1.0 user needs one manual that reads in order, can be searched, and matches the release they installed.

## What Changes

- **One project manual over the existing Markdown.** The pages stay next to the code they describe. A table of contents at the repository root sorts them into the ten chapters of #1565: introduction, getting started, tutorials, modelling guide, operations guide, XANA, reference, architecture and background, development, release notes and legal.
- **New pages for the gaps a 1.0 user meets first:** introduction, key concepts and glossary, getting started on k3d with a first alert, and the operations guide's installation and upgrade pages. Duplicates are linked, not copied.
- **XANA's chapter comes from XANA's repository,** checked out when the manual is built: for a release, the XANA release paired with it, named in `docs/xana-release`; otherwise XANA's `main`.
- **The build is strict.** A page in no chapter, a link to a missing page or a missing anchor fails it. A Pull Request that changes documentation runs that build.
- **A link to a repository file that is no page** (a workflow, a test, a script) leads to that file on GitHub.
- **One version of the manual per release,** published on GitHub Pages with a version selector; the newest release is the default. A release candidate is published as a version of its own and never becomes the default.
- **CONTRIBUTING:** whoever changes behaviour updates the page that describes it, and reviews check it.

## Out of Scope

- Generated reference pages (command-line help, Helm values, the specifications as pages): later releases.
- Writing every missing page of the ten chapters: 1.0 has the skeleton and the first gaps; later releases fill the rest.
- Moving or rewriting existing Markdown beyond fixing links that lead nowhere.
- A manual for unreleased work in progress on `main`: the published versions are the releases.

## Impact

- **Components:** documentation (new pages under `docs/`, link fixes in existing READMEs), a table of contents `mkdocs.yml` and a build script `docs/build.sh`, CI (a workflow for the manual: the strict build on Pull Requests, publishing on a release tag), `CONTRIBUTING.md`.
- **Contracts:** no contract between components changes.
- **Repository settings:** GitHub Pages must serve the branch the publishing writes to; a maintainer sets this once.
- **Specifications:** a new capability `ci/project-manual`.
