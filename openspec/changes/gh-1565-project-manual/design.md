## Context

The documentation is Markdown in place: component READMEs, `wiki/`, guides in the component folders, the specifications. XANA's documentation lives in its own repository. Releases are `v*` tags; `release.yaml` builds and publishes the images of a tag. The repository has no GitHub Pages site yet.

## Goals / Non-Goals

Goals: one manual over the Markdown where it is, a strict build that catches broken links and pages in no chapter, XANA as a chapter, one version per release.

Non-goals: generated reference pages and every missing page (later releases); moving files.

## Decisions

### MkDocs with the Material theme, reading the Markdown in place

A table of contents `mkdocs.yml` at the repository root names every page where it lives; the documentation directory is the repository root, and what is no page of the manual is left out explicitly.

Alternatives considered:
- *Copy the pages into a `docs/` tree at build time:* links between pages and to code break or need rewriting, and the copy invites edits in the wrong place.
- *Docusaurus or Sphinx:* both expect their own tree and syntax (MDX, reStructuredText); the existing GitHub-flavoured Markdown reads with fewer changes in MkDocs.
- *A GitHub wiki:* no versions, no build check, and the pages leave the repository.

### Strict build with anchors checked, slugs as GitHub makes them

Missing pages, missing anchors and pages in no chapter are warnings that the strict mode turns into failures. Heading anchors are generated as GitHub generates them, so that a link that works on GitHub works in the manual and the other way round.

Alternatives considered: *a separate link checker (lychee, markdown-link-check):* it doesn't know the table of contents, so it can't find pages in no chapter, and it would check external links, which makes the build depend on other sites.

### Links to repository files that are no page lead to GitHub

A hook of the build rewrites a link to a repository file that is no page (`.github/`, tests, scripts) into a link to that file on GitHub at the ref being built.

Alternatives considered: *leave such links out of the manual:* they are useful in the READMEs on GitHub and would be lost; *exclude the pages that have them:* most READMEs link to scripts.

### XANA checked out at build time

`docs/build.sh` clones XANA's repository into `xana/` at `XANA_REF`, or links a local checkout (`XANA_DIR`). A release tag's build sets `XANA_REF` from `docs/xana-release`, a one-line file naming the XANA tag that pairs with the release, and fails when that tag doesn't exist; every other build uses XANA's `main`.

Alternatives considered: *a Git submodule:* pins a commit that needs updating in this repository for every XANA change; *XANA publishes its own manual:* two sites, two searches, no shared glossary.

Implication: a release needs the paired XANA tag before its own tag is pushed, and `docs/xana-release` updated in the release commit. Until XANA has a release, a DigitalTwin release can't publish its manual; the build says so.

Alternatives considered for the reference: *a workflow input or repository variable:* not part of the tagged commit, so rebuilding an old release could take another XANA version; *the same tag in both repositories:* the versions of the two projects need not match.

### Versions with mike on GitHub Pages

`mike` publishes each release as a version directory on the `gh-pages` branch, with an alias `latest` for the default and a version selector in the theme. The release tag's workflow builds strictly before publishing. A release candidate (`v*-rc*`) is published as its own version without the `latest` alias, so it can be read and checked but is never what a reader gets by default.

Alternatives considered for release candidates: *not published:* the manual of a candidate couldn't be checked before the release; *published as the default:* a reader would get unreleased behaviour.

Alternatives considered: *Read the Docs:* an outside service and account; *one unversioned site from `main`:* a 1.0 user would read about behaviour of a later release.

### A workflow of its own

The manual gets a workflow of its own: on Pull Requests that change Markdown, `mkdocs.yml` or the build, the strict build; on a `v*` tag, the strict build and the publishing. It doesn't join `Build`, whose jobs build components, nor `release.yaml`, whose failure would then also block images.

## Risks / Trade-offs

- **External pages can't be checked.** Links to other sites are not checked; a dead external link is not caught.
- **XANA's `main` can break the manual's build.** A broken link in XANA fails this repository's check. The check names the XANA page, and the fix belongs in XANA.
- **GitHub Pages must be configured once** by a maintainer to serve `gh-pages`; until then publishing writes the branch but no site is served.

## Migration Plan

None: the Markdown stays where it is. Four links in existing READMEs that led to missing pages are fixed.
