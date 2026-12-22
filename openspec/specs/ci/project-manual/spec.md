# ci/project-manual Specification

## Purpose

Defines the project manual: one manual over the Markdown that stays next to the code, built strictly, with XANA's documentation as a chapter of its own, and published in one version per release.

## Requirements

### Requirement: Every page in a chapter
The manual SHALL show the repository's Markdown pages in the order of a table of contents with the chapters introduction, getting started, tutorials, modelling guide, operations guide, XANA, reference, architecture and background, development, and release notes and legal. A Markdown page SHALL be in a chapter unless the table of contents leaves it out on purpose.

#### Scenario: A page is in no chapter
- **WHEN** a new Markdown page is added and neither listed in a chapter nor left out on purpose
- **THEN** the build of the manual fails and names the page

#### Scenario: A page left out on purpose
- **WHEN** a page is left out on purpose, such as an agent instruction file or a test's fixture
- **THEN** the build passes and the manual doesn't show it

### Requirement: Links that lead somewhere
The build SHALL fail on a link to a page that doesn't exist and on a link to an anchor that the page doesn't have. A link to a file in the repository that is no page of the manual SHALL lead to that file on GitHub, at the version the manual was built from.

#### Scenario: A broken link
- **WHEN** a page links to a page or an anchor that doesn't exist
- **THEN** the build fails and names the page and the link

#### Scenario: A link to a repository file
- **WHEN** a page links to a workflow, a script or a test file of the repository
- **THEN** the manual's link leads to that file on GitHub, at the commit or tag the manual was built from

### Requirement: XANA's chapter from XANA's repository
The manual SHALL take XANA's pages from XANA's repository or a local checkout. A tag D SHALL build with the newest XANA release (by number, no candidate) whose `docs/digitaltwin-release` names a DigitalTwin release not newer than D, a candidate of D counting as D's release; one without a valid file SHALL be skipped with a note; without any, `main`. A pin in `docs/xana-release` SHALL win unless it needs a newer DigitalTwin. Other builds SHALL use `main` or a given reference.

#### Scenario: Built for a Pull Request
- **WHEN** the manual is built for a Pull Request
- **THEN** its XANA chapter holds the pages of XANA's `main` branch

#### Scenario: Built for a release
- **WHEN** the tag `v1.0.0` is built, its `docs/xana-release` is empty, XANA has the tags `v1.9.0`, `v1.10.0` and `v1.11.0-rc1`, and each declares DigitalTwin `v1.0.0`
- **THEN** its XANA chapter holds the pages of XANA's `v1.10.0`, whatever XANA's `main` holds by then

#### Scenario: A XANA release that needs a newer DigitalTwin
- **WHEN** the tag `v1.0.0` is built, XANA's `v1.10.0` declares DigitalTwin `v1.1.0`, and XANA's `v1.9.0` declares `v1.0.0`
- **THEN** its XANA chapter holds the pages of XANA's `v1.9.0`, and the build says that XANA `v1.10.0` needs DigitalTwin `v1.1.0`

#### Scenario: No declaration
- **WHEN** a release tag is built and XANA's newest release has no `docs/digitaltwin-release`, an empty one, or one that names no release tag
- **THEN** that XANA release is skipped, the build says why, and the next older XANA release is considered

#### Scenario: Built for a release candidate
- **WHEN** the tag `v1.1.0-rc1` is built, XANA's `v1.1.0` declares DigitalTwin `v1.1.0` and XANA's `v1.2.0` declares `v1.2.0`
- **THEN** its XANA chapter holds the pages of XANA's `v1.1.0`

#### Scenario: XANA has no release yet
- **WHEN** a release tag is built and XANA has no tag `v*` other than release candidates, or each XANA release needs a newer DigitalTwin
- **THEN** its XANA chapter holds the pages of XANA's `main`, and the build succeeds

#### Scenario: A pinned XANA release
- **WHEN** a release tag is built, its `docs/xana-release` names XANA's `v1.9.0`, and XANA's newest release is `v1.10.0`
- **THEN** its XANA chapter holds the pages of XANA's `v1.9.0`

#### Scenario: The paired XANA release doesn't exist
- **WHEN** a release tag is built and its `docs/xana-release` names a XANA tag that doesn't exist
- **THEN** the build fails, naming the reference, and nothing is published

#### Scenario: A pinned XANA release that needs a newer DigitalTwin
- **WHEN** the tag `v1.0.0` is built and its `docs/xana-release` names XANA's `v1.1.0`, which declares DigitalTwin `v1.1.0`
- **THEN** the build fails, naming the pin and the DigitalTwin release it needs, and nothing is published

#### Scenario: Built locally against a local checkout
- **WHEN** someone builds the manual with a local XANA checkout named
- **THEN** its XANA chapter holds that checkout's pages

### Requirement: The strict build on Pull Requests
A Pull Request that changes a Markdown file, the table of contents or the manual's build SHALL run the strict build of the manual, and fail when it fails. It SHALL publish nothing.

#### Scenario: A Pull Request with a broken link
- **WHEN** a Pull Request changes a README so that it links to a missing page
- **THEN** the manual's check of the Pull Request fails, and nothing is published

#### Scenario: A Pull Request without documentation
- **WHEN** a Pull Request changes no Markdown file, no table of contents and no build of the manual
- **THEN** the manual's check doesn't run

### Requirement: One version per release
A release tag SHALL publish the manual of that tag on GitHub Pages as a version of its own, named after the release, beside the versions published before. The newest release SHALL be the version shown by default, and every page SHALL offer the published versions to choose from. A release candidate's tag (`-rc<number>`) SHALL be published as a version of its own and never become the default.

#### Scenario: A release is published
- **WHEN** the tag `v1.0.0` is pushed
- **THEN** the manual of `v1.0.0` is published as version `v1.0.0`, becomes the default version, and the earlier versions stay available

#### Scenario: A release candidate
- **WHEN** the tag `v1.0.0-rc1` is pushed while `v0.10` is the default
- **THEN** the manual of `v1.0.0-rc1` is published as version `v1.0.0-rc1` and offered in the version selector, and `v0.10` stays the default

#### Scenario: Choosing a version
- **WHEN** a reader opens a page of the default version and chooses an earlier version
- **THEN** the manual of the earlier version is shown

#### Scenario: A build that fails is not published
- **WHEN** the strict build of a release tag fails
- **THEN** nothing is published, and the versions published before stay as they are

### Requirement: The XANA reference on every page
Every page's footer SHALL name the XANA reference of the XANA chapter: the XANA release and the DigitalTwin release it declares, or the branch and short commit marked as not released. While it is no XANA release, every XANA page SHALL start with "XANA: not released yet, from <reference> at <short commit>". Every published version SHALL carry a record: manual version, XANA reference, commit, whether a release, and the declared DigitalTwin release.

#### Scenario: Built with a XANA release
- **WHEN** the manual of `v1.0.0` is built with XANA's `v1.0.0`, which declares DigitalTwin `v1.0.0`
- **THEN** every page's footer says "XANA chapter: v1.0.0 (for DigitalTwin v1.0.0 and later)", no page carries the banner, and the version's record names `v1.0.0` as a release that needs DigitalTwin `v1.0.0`

#### Scenario: Built with XANA's main
- **WHEN** the manual of `v1.0.0` is built with XANA's `main` at commit `abc1234…`
- **THEN** every page of the XANA chapter starts with "XANA: not released yet, from main at abc1234", every page's footer says "XANA chapter: main at abc1234, not released", and the record names `main`, the commit, no release and no declared DigitalTwin release

#### Scenario: Pages outside the XANA chapter
- **WHEN** the manual is built with XANA's `main`
- **THEN** pages outside the XANA chapter, such as a tutorial that uses XANA, carry no banner

### Requirement: A later XANA release updates the latest version
Daily, and when started by hand, the manual's workflow SHALL find DigitalTwin's latest release, the default version or else the highest release tag, and read its record. When XANA has a newer release than recorded whose declared DigitalTwin release is not newer than that version, the version SHALL be rebuilt from its tag and published under the same version and aliases. Other XANA releases, a pinned version and a version without record SHALL trigger nothing.

#### Scenario: XANA releases after DigitalTwin
- **WHEN** `v1.0.0` is the default version, its record names XANA's `main`, and XANA then tags `v1.0.0`, which declares DigitalTwin `v1.0.0`
- **THEN** the next daily run rebuilds the manual of `v1.0.0` with XANA's `v1.0.0`, publishes it as version `v1.0.0`, and `v1.0.0` stays the default

#### Scenario: A newer XANA release
- **WHEN** the record of the latest version names XANA's `v1.9.0` and XANA tags `v1.10.0`, which declares that version or an older DigitalTwin release
- **THEN** the next daily run rebuilds that version with XANA's `v1.10.0`

#### Scenario: A XANA release that needs a newer DigitalTwin
- **WHEN** the record of the latest version `v1.0.0` names XANA's `v1.0.0` and XANA tags `v1.2.0`, which declares DigitalTwin `v1.1.0`
- **THEN** the daily run publishes nothing and says that XANA `v1.2.0` needs DigitalTwin `v1.1.0`

#### Scenario: No declaration
- **WHEN** the record of the latest version names XANA's `v1.0.0` and XANA tags `v1.1.0` without a valid `docs/digitaltwin-release`
- **THEN** the daily run publishes nothing and says why

#### Scenario: A XANA release candidate
- **WHEN** the record of the latest version names XANA's `v1.0.0` and XANA tags `v1.1.0-rc1`
- **THEN** the daily run publishes nothing

#### Scenario: Nothing newer
- **WHEN** the record of the latest version names XANA's newest release
- **THEN** the daily run ends successfully and publishes nothing

#### Scenario: No DigitalTwin release yet
- **WHEN** DigitalTwin has no release tag and no published version
- **THEN** the daily run ends successfully and publishes nothing

#### Scenario: A pinned version
- **WHEN** the latest release's `docs/xana-release` names a XANA tag and XANA tags a newer release
- **THEN** the daily run publishes nothing

#### Scenario: Started by hand with a forced rebuild
- **WHEN** the workflow is started by hand with the rebuild forced and the latest version already shows XANA's newest release
- **THEN** that version is rebuilt and published under the same version and aliases

#### Scenario: A rebuild that fails
- **WHEN** the rebuild of the latest version fails its strict build
- **THEN** nothing is published, and the version stays as it was

### Requirement: A release whose manual failed is built again
Daily, and when started by hand, before the rule for the latest version, the manual's workflow SHALL build and publish DigitalTwin's newest release, its highest release tag by number, when GitHub Pages has no version of it and its tag has the versioned manual. While that build fails, the run SHALL fail and the next run SHALL try again. A failed manual SHALL NOT block the release. Release candidates and releases older than a published one SHALL NOT be retried.

#### Scenario: The newest release is not published yet
- **WHEN** the tag `v1.1.0` failed its manual build, so GitHub Pages has `v1.0.0` as the default version and no `v1.1.0`
- **THEN** the next daily run builds the manual of `v1.1.0` from its tag, says "v1.1.0 is not published yet", publishes it as version `v1.1.0`, and `v1.1.0` becomes the default

#### Scenario: Still failing
- **WHEN** the daily run builds the unpublished newest release `v1.1.0` and its strict build still fails, for example because the paired XANA reference lacks a page DigitalTwin's `mkdocs.yml` names
- **THEN** nothing is published, the run fails, and the next daily run tries `v1.1.0` again

#### Scenario: An older release unpublished
- **WHEN** GitHub Pages has no version of `v1.0.0`, but has `v1.1.0`, the newer release
- **THEN** the daily run doesn't build `v1.0.0` and applies the rule for the latest version to `v1.1.0`

#### Scenario: Only a release candidate unpublished
- **WHEN** the tag `v1.1.0-rc1` failed its manual build and the newest release `v1.0.0` is published
- **THEN** the daily run doesn't build `v1.1.0-rc1`
