## 1. The manual's structure

- [ ] 1.1 `mkdocs.yml` at the repository root with the ten chapters and every existing page sorted in; pages that are no part of the manual left out explicitly. Verified: `docs/build.sh` passes with no warning, and a page added to no chapter fails it.
- [ ] 1.2 New pages: introduction, key concepts, glossary, getting started on k3d with a first alert, installation, upgrade, the XANA chapter's first page. Verified: they are in the build and every term is defined before it is used, with glossary links.
- [ ] 1.3 Links in existing READMEs that led to missing pages are fixed. Verified: the strict build passes; the README links still work on GitHub.
- [ ] 1.4 Heading anchors as GitHub makes them. Verified: a link to `#some-heading` that works on GitHub resolves in the manual (a test page in the build check).

## 2. The build

- [ ] 2.1 `docs/build.sh` clones XANA (`XANA_REF`, default `main`) or links `XANA_DIR`, then builds strictly; `docs/build.sh serve` serves locally. Verified: both modes run; the XANA chapter shows the checkout's pages.
- [ ] 2.5 `docs/xana-release` names the paired XANA tag; a release build reads it and fails, naming the reference, when the file is missing or the tag doesn't exist. Verified: a test of the release build with an existing, a missing and an unknown reference.
- [ ] 2.2 A hook that points links to repository files that are no page at GitHub, at the ref being built. Verified: a test of the hook (a link to a workflow and to a test file becomes a GitHub link with the ref; a page link stays).
- [ ] 2.3 Pinned build dependencies in `docs/requirements.txt`. Verified: a fresh virtual environment builds the manual.
- [ ] 2.4 Failing cases as tests of the build: a page in no chapter, a link to a missing page, a link to a missing anchor. Verified: each fails the build in the test, naming the page.

## 3. CI and publishing

- [ ] 3.1 A workflow `manual.yaml`: the strict build on Pull Requests that change `**/*.md`, `mkdocs.yml`, `docs/**` or the workflow; nothing is published. Verified: it runs and passes on this Pull Request; a commit with a broken link fails it.
- [ ] 3.2 On a `v*` tag: the strict build with the paired XANA release, then `mike deploy <tag> latest --update-aliases --push` to `gh-pages`; a `-rc<n>` tag is deployed without the `latest` alias. Verified: dry runs with test tags in a fork: a release becomes the default, a release candidate is listed but not the default; a failing build publishes nothing.
- [ ] 3.3 Repository setting: GitHub Pages serves `gh-pages`. Verified by a maintainer after the first release tag: the site shows the version.

## 4. Contributing

- [ ] 4.1 `CONTRIBUTING.md`: whoever changes behaviour updates the page that describes it; reviews check it; how to build the manual locally. Verified: the section is in the manual's development chapter.
