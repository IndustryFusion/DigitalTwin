## Purpose

What every container image published from this repository carries, so that anybody can find out what is in it, under which licenses, how it was built, and where its source code is.

## ADDED Requirements

### Requirement: License files and labels in every image
Every published image SHALL have a directory `/licenses` with `LICENSE`, `NOTICE`, `THIRD-PARTY-LICENSES.md` and a text that says where the source code is. It SHALL have the labels `org.opencontainers.image.` `licenses`, `source`, `revision`, `version`, `base.name` and `base.digest`.

#### Scenario: Looking into an image
- **WHEN** somebody lists `/licenses` and the labels of a published image
- **THEN** the files are there, and the labels name the commit, the version and the base image with its digest

### Requirement: License texts of what an image contains
For every package of an image, its license text and copyright notices SHALL be in the image: where its distributor puts them, or in `/licenses`. The label `licenses` SHALL name the license of this repository's part, and the text in `/licenses` SHALL say that other licenses apply to the rest and where they are.

#### Scenario: A package of the base system
- **WHEN** somebody looks for the license of a package that the SBOM names
- **THEN** its text is in the image

#### Scenario: A base image that removed the texts
- **WHEN** a base image has no license text for one of its packages
- **THEN** the check fails and names the package, until the text is in `/licenses`

### Requirement: SBOM and provenance attached
Every published image SHALL carry an SBOM (SPDX) and a provenance record as attestations of its index.

#### Scenario: Reading the SBOM from the registry
- **WHEN** somebody inspects a published image with Docker's own tools
- **THEN** they get its SBOM with the packages of the base system and of the application, and the record of its build

### Requirement: The tested image is the published one
The nightly and the release workflow SHALL publish the image that passed the tests, with the same digest and with its attestations. Images SHALL be published by these two workflows only.

#### Scenario: A nightly
- **WHEN** the nightly publishes an image
- **THEN** the digest on Docker Hub equals the digest of the image the tests ran with

#### Scenario: Failed tests
- **WHEN** the tests fail
- **THEN** nothing is published

### Requirement: Source code of what asks for it
For every package of an image, of its base system or of an application, whose license is of the GPL, LGPL, AGPL, MPL, EPL or CDDL family, or is unknown after a look-up where the package is published, the source image of the same release SHALL hold the source of exactly that version. It SHALL have a list of every package with its images, license, version and file. A missing source SHALL stop the release and be named, unless a reviewed exception gives the reason.

#### Scenario: A package under the GPL
- **WHEN** a release's image contains a package under the GPL
- **THEN** the source image holds its source files, and their checksums match those of the distributor

#### Scenario: A library of an application
- **WHEN** a jar in a release's image is under the LGPL, also one that the base image brought along
- **THEN** the source image holds the source of exactly its version

#### Scenario: A package without a known license
- **WHEN** neither the SBOM nor the place where it is published names a license for a package
- **THEN** its source is collected as if the license asked for it

#### Scenario: A source that can't be found
- **WHEN** no distributor has the exact version
- **THEN** the job fails and names the package, its version and the images, and the release's images are not published

### Requirement: Sources of a release are kept
The source image of a release SHALL be available at least as long as the images of that release.

#### Scenario: An older release
- **WHEN** somebody takes an image of an older release that is still offered
- **THEN** the source image it names is there, too

### Requirement: Nightly images say where the sources are
Nightly images SHALL be offered for 30 days only: once a week, older ones SHALL be deleted, and the run SHALL list them. A nightly SHALL publish the same list, with each source package's exact version and its distributor's address, but not the files. Its images SHALL say in `/licenses` that they are test builds, where the list is, and that releases come with the source code.

#### Scenario: Somebody uses a nightly
- **WHEN** somebody reads `/licenses` in an image of a nightly
- **THEN** they find the list for that nightly, and each entry leads to the source package at its distributor

### Requirement: Check after publishing
After every nightly and release a job SHALL read each published image from Docker Hub without credentials and check the files, the license texts, the labels, the SBOM, the provenance, and, for a release, that the source image is complete, for a nightly the list. A missing part SHALL fail the run and be named.

#### Scenario: An image without an SBOM
- **WHEN** a published image has no SBOM
- **THEN** the check fails and names the image and what is missing

### Requirement: Docker Hub pages
The Docker Hub page of every published image SHALL say what the image is, with a link to its source repository, its license as the next requirement says, where the source code of the packages is and how to get it, which tags are supported, and where to get help. The texts SHALL be kept in the repository and set on every release and when started by hand.

#### Scenario: A release
- **WHEN** a release is published
- **THEN** each image's page on Docker Hub has its short and its full description from the repository

#### Scenario: A page that differs
- **WHEN** a published page differs from the text in the repository
- **THEN** the check after publishing fails and names the image

### Requirement: License part of a Docker Hub page
The license part of each page SHALL name the image's main component and that component's license where the image is mainly third-party software, then what this repository adds and that it is under Apache-2.0, then that the image contains other software under its own licenses, listed in `/licenses` and in the SBOM. It SHALL give no legal advice beyond that.

#### Scenario: An image that is mainly third-party software
- **WHEN** somebody reads the page of the Scorpio image
- **THEN** it names Scorpio and its license, BSD-3-Clause, before what this repository adds under Apache-2.0

#### Scenario: An image of this repository
- **WHEN** somebody reads the page of the kafka-bridge image
- **THEN** it names Apache-2.0 for the image's own code, and `/licenses` and the SBOM for the rest

### Requirement: Documented for users
The README SHALL say how to read the SBOM and how to get the source code.

#### Scenario: Following the README
- **WHEN** somebody follows it with a published image
- **THEN** they get the SBOM and the source package of a chosen package
