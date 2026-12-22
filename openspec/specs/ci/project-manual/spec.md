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
The manual SHALL take XANA's pages from XANA's repository, checked out when it is built. A release tag SHALL build with the XANA release that pairs with it, named in the file `docs/xana-release` of the tagged commit; a Pull Request and every other build SHALL use XANA's `main` branch, unless a reference is given. A local checkout SHALL be usable in its place.

#### Scenario: Built for a Pull Request
- **WHEN** the manual is built for a Pull Request
- **THEN** its XANA chapter holds the pages of XANA's `main` branch

#### Scenario: Built for a release
- **WHEN** the tag `v1.0.0` is built and its `docs/xana-release` names XANA's tag `v1.0.0`
- **THEN** its XANA chapter holds the pages of XANA's `v1.0.0`, whatever XANA's `main` holds by then

#### Scenario: The paired XANA release doesn't exist
- **WHEN** a release tag is built and its `docs/xana-release` is missing or names a XANA tag that doesn't exist
- **THEN** the build fails, naming the reference, and nothing is published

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
