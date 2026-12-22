Issue: #1628

## Why

The manual of a DigitalTwin release is built with the XANA release named in `docs/xana-release` and refuses to build without one (#1565). But DigitalTwin is released first and XANA pairs with an existing DigitalTwin release later, close in time but not tied: a DigitalTwin release tag can't name a XANA release that doesn't exist yet, so the release's manual couldn't be built.

## What Changes

- **Every XANA release declares the DigitalTwin release it needs** in `docs/digitaltwin-release` of its tag.
- **A release's XANA chapter comes from the newest XANA release for it at the time it is built:** the highest `v*` tag that is no release candidate, compared by version number, whose declared DigitalTwin release is not newer than the DigitalTwin tag (a DigitalTwin release candidate counts as its release). XANA releases that need a newer DigitalTwin, or declare nothing valid, are skipped. Release candidates of DigitalTwin still never become the default.
- **While no XANA release fits, the chapter comes from XANA's `main`,** and every XANA page says so: "XANA: not released yet, from main at <short sha>".
- **`docs/xana-release` becomes an optional pin:** a XANA tag named there is used (and must exist and not need a newer DigitalTwin); empty means the rule above.
- **The XANA reference is recorded and shown:** `xana.json` next to the pages of every published version names the manual version, the XANA reference and commit, whether it is a release, and the DigitalTwin release it declares; the footer of every page names the reference and that DigitalTwin release.
- **A later XANA release updates DigitalTwin's latest release:** a daily run of the manual's workflow, and a manual start, rebuild DigitalTwin's latest release from its own tag with a newer XANA release that doesn't need a newer DigitalTwin, under the same version and aliases. XANA's release candidates trigger nothing; no secret in XANA's repository is needed.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ci/project-manual`: the XANA chapter of a release comes from the newest XANA release whose declared DigitalTwin release fits, or `main` with a banner, with `docs/xana-release` as an optional pin; the XANA reference is recorded and shown on every page; a later XANA release rebuilds DigitalTwin's latest release.

## Out of Scope

- Rebuilding older DigitalTwin releases or release candidates when XANA releases: only the latest release follows.
- A dispatch from XANA's release workflow to this repository: the daily run replaces it.
- Following XANA's `main` between releases: a version built from `main` is rebuilt only by XANA's first release or a manual start.
- Releases published before this change: they have no record and are left alone.
- XANA's side: its release check verifying that `docs/digitaltwin-release` names an existing DigitalTwin release (a follow-up in XANA's repository).

## Impact

- **Components:** the manual's build (`docs/build.sh`, a new hook and script under `docs/hooks/`, `mkdocs.yml`), its workflow (`.github/workflows/manual.yaml`: a daily schedule and a manual start), `CONTRIBUTING.md` and the XANA chapter's first page.
- **Contracts:** no contract between components changes.
- **Repository settings:** none beyond #1565's GitHub Pages setting; the scheduled run uses the workflow's own token.
- **Specifications:** `ci/project-manual` changes.
