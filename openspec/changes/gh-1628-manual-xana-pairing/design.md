## Context

See proposal.md for the problem. #1565 built the manual with `docs/build.sh`: it checks XANA out into `xana/` at `XANA_REF` and runs the strict MkDocs build; `release <tag>` took `XANA_REF` from `docs/xana-release` and failed when it was empty or named no XANA tag. `.github/workflows/manual.yaml` builds on Pull Requests and, on a `v*` tag, publishes the version with `mike` (a release with the alias `latest` and as default, a release candidate without alias). A hook of the build (`docs/hooks/repo_links.py`) already reads `MANUAL_REF` and `XANA_REF`.

## Goals / Non-Goals

**Goals:** a release's manual builds whatever XANA's state; the reader sees which XANA it shows; the latest release follows XANA's next release without anyone in either repository doing anything.

**Non-Goals:** following XANA's `main` between releases; rebuilding versions other than the latest release; a XANA-side workflow.

## Decisions

### The XANA reference is chosen when the manual is built

`docs/build.sh release <tag>` reads XANA's tags with `git ls-remote` and goes through its releases, the `v<number>(.<number>)*` tags compared by number (`v1.10.0` > `v1.9.0`; a tag with any suffix, such as `-rc1`, is no release), newest first. It takes the first whose `docs/digitaltwin-release` names a DigitalTwin release not newer than `<tag>` (see "Decisions confirmed in review"). Without one it takes `main`. A non-empty `docs/xana-release` is used as is, must exist and must not need a newer DigitalTwin. The choice is a small Python script next to the hooks (`docs/hooks/xana_pairing.py choose`), so that the build, the hook and the scheduled check share one definition of "release" and "newer".

Alternatives considered:
- *Pin only (`docs/xana-release` required, as in #1565):* fails the release order: DigitalTwin's tag comes before XANA's release, so the pin can't name it.
- *Always XANA's `main`:* a version would show unreleased XANA behaviour, and later rebuilds would change it silently.
- *`sort -V` in bash:* would need a second copy of the comparison for the scheduled check.

### Banner, footer and record from one hook

A second hook of the build, the same file as the script, computes the record from `MANUAL_REF`, `XANA_REF` and the commit of `xana/` (only when `xana/` is a checkout of its own). It appends the footer line to the theme's copyright line, so it shows on every page without a theme override; puts a warning admonition after the first heading of every page under `xana/` and `docs/xana/` while the reference is no release, so the heading stays the page's title; and writes `xana.json` into the built site. `mike` builds the site itself, so the record lands next to the version's pages on `gh-pages` as `<version>/xana.json`: `{"manual": "<tag>", "xana": "<ref>", "xana_sha": "<sha>", "released": true|false, "xana_needs": "<DigitalTwin release>"|null}`. "Released" means the reference is a release by the same rule as the choice; `xana_needs` is the DigitalTwin release the XANA release declares (`null` for `main`, and for a pin without a declaration), passed by `docs/build.sh` as `XANA_NEEDS`. The footer then reads "XANA chapter: v1.1.0 (for DigitalTwin v1.0.0 and later)".

Alternatives considered: *a theme override (`overrides/partials/footer.html`):* a template copy to maintain across theme updates; *the record in `versions.json`'s properties:* `mike` rewrites that file and its properties are not meant for this; *a banner via `extra.announce`:* it would show on every page, not only XANA's.

### Publishing in the build script

`docs/build.sh publish <tag>` runs the release build and then `mike deploy`: the alias decision (`xana_pairing.py aliases`) gives `latest` for a release and nothing for a release candidate; with `latest` the version also becomes the default. The workflow's tag job and the scheduled job call the same command, and the `mike` build sees the same `XANA_REF` the strict build used. A failing strict build stops the script before `mike` runs. Re-deploying an existing version keeps its aliases (`mike` adds aliases, it doesn't drop them).

### The scheduled check in the manual's workflow

`manual.yaml` gets a daily `schedule` and a `workflow_dispatch` with a boolean `force`. A job `follow-xana` checks out the default branch with tags, fetches `gh-pages`, and runs `xana_pairing.py rebuild <XANA's URL> [--force]`, which prints `rebuild=`, `version=` and `reason=` for `$GITHUB_OUTPUT`. DigitalTwin's latest release is the version whose aliases hold `latest` in `versions.json`, else the highest release tag. It rebuilds when a XANA release newer than the recorded reference (any release, if the recorded reference is no release) declares a DigitalTwin release not newer than the version; a newer XANA release that needs a newer DigitalTwin, or has no valid declaration, is not built into it, and `reason=` says so ("XANA v1.2.0 needs DigitalTwin v1.1.0"). It doesn't when DigitalTwin has no release, the version has no record, its tag pins `docs/xana-release`, or XANA has only release candidates. On `rebuild=true` the job checks out the version's tag and runs that tag's `docs/build.sh publish`. Publishing jobs share one concurrency group, so a tag's publishing and the scheduled one never push to `gh-pages` at once.

Alternatives considered:
- *A dispatch from XANA's release workflow (`repository_dispatch`):* needs a token with write access to this repository stored as a secret in XANA's repository; the daily run needs none, at the cost of up to a day's delay.
- *Rebuild every published version:* older versions would change under readers who chose them; only the default follows.
- *The decision inline in the workflow's YAML:* not testable without running the workflow.

## Decisions confirmed in review

### Pairing by the DigitalTwin release a XANA release declares

Every XANA release tag carries `docs/digitaltwin-release`, one line naming the DigitalTwin release (`v<number>(.<number>)*`) it needs. The manual of DigitalTwin's tag D takes the newest XANA release whose declaration is not newer than D, compared by number (`v1` equals `v1.0.0`). For a release candidate D = `vX.Y.Z-rcN` the comparison uses `vX.Y.Z`: the candidate is that release's candidate, so it accepts a XANA release declaring `vX.Y.Z`. A XANA release declaring a newer DigitalTwin is skipped; one without the file, with an empty file, or with anything but one release tag (a release candidate included) is skipped with a printed note, since it can't say what it pairs with. Without any, `main` with the banner. A pin in `docs/xana-release` still wins, but a pinned release that declares a newer DigitalTwin than D fails the build with a message naming both; a pinned release without a declaration is used with a note, the pin being explicit. The daily rebuild applies the same rule against DigitalTwin's latest release.

The declarations are read without cloning XANA: a temporary bare repository fetches one tag at a time (`git fetch --depth 1 <url> refs/tags/<t>:refs/tags/<t>`, newest first, stopping at the first that qualifies) and reads `git show <t>:docs/digitaltwin-release`. A failing fetch (network) fails the build or the check with git's message.

Alternative rejected: *XANA's newest release regardless of what it needs:* a XANA release built against a later DigitalTwin would be shown in the manual of an older DigitalTwin release, and the daily run would put it into a version it doesn't work with.

### The navigation risk accepted for 1.0, and the retry

DigitalTwin's `mkdocs.yml` names XANA's pages in its navigation, so a paired XANA reference that lacks one of them fails the strict build of that version. Accepted for 1.0 and documented in `CONTRIBUTING.md` ("Documentation"): a failed manual build never blocks a DigitalTwin release (the manual is a workflow of its own). Before the rule for the latest version, the daily run builds DigitalTwin's newest release, its highest release tag by number (no release candidate), when `versions.json` on `gh-pages` has no version of it and its tag has `docs/hooks/xana_pairing.py` (older tags, such as `v0.10`, have no versioned manual and are never built); `reason=` says "v1.1.0 is not published yet". A still-failing build fails the job, which is the retry signal, and the next day tries again. Only the newest release is retried: once a newer release is published it wins, and an older unpublished release is left alone. Release candidates are not retried. `--force` still rebuilds the latest version.

Follow-up for 1.1: "XANA owns its chapter's navigation", a DigitalTwin issue in milestone 1.1, so that XANA's pages and the navigation naming them come from the same XANA reference.

## Behaviours to weigh in review

- **Pull Request builds show the banner and "not released" footer** on XANA pages, since they use XANA's `main`. They publish nothing; it states what the preview shows.
- **A version built from XANA's `main` is not rebuilt when `main` moves,** only by XANA's first release or a forced manual start: a published version changes only when XANA releases.
- **A pin freezes the version:** the daily run leaves a pinned version alone even when XANA releases something newer; a forced start rebuilds it with the same pin.
- **Only the default version follows XANA.** An older release or a release candidate keeps the XANA reference it was built with.
- **A release tag of a later DigitalTwin version wins the default** as before; the daily run then follows that version.
- **Up to a day's delay** between a XANA release and the updated manual, unless someone starts the workflow by hand.
- **A tag like `v1.0.0-hotfix` counts as no release,** as a release candidate does: only `v<number>(.<number>)*` is a release.
- **Releases published before this change have no record** and are never rebuilt automatically; a forced start rebuilds them only if their tag has this build.

## Risks / Trade-offs

- [The rebuild runs the tag's own build, which may predate a later fix of the build] → the scheduled job uses the tag's `docs/build.sh`, `mkdocs.yml` and requirements, so the version's pages and table of contents match its tag; a fix of the build reaches the next release.
- [XANA's newest release breaks the strict build of the latest version, e.g. a link to a page that the older table of contents lacks] → the rebuild fails, nothing is published, the run is red and names the page; the version keeps its earlier XANA chapter.
- [`ls-remote` against XANA fails (network)] → the build or the check fails with git's message; nothing is published.
- [Two publishing runs at once] → one concurrency group for the publishing jobs, never cancelled.

## Follow-ups

- XANA's release check should verify that `docs/digitaltwin-release` names an existing DigitalTwin release before a XANA release is tagged. That is a change in XANA's repository, outside this change; until then a missing or malformed declaration only makes this manual skip that XANA release, with a note.

## Migration Plan

`docs/xana-release` is already empty in the repository, which now means "XANA's newest release". The first release tag after this change publishes with a record. Rollback: revert; versions published in between keep their `xana.json`, which nothing else reads.
