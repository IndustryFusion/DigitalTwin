## Purpose

What every container image published from this repository carries, so that anybody can find out what is in it, under which licenses, how it was built, and where its source code is.

## ADDED Requirements

### Requirement: License files and labels in every image
Every published image SHALL have a directory `/licenses` with `LICENSE`, `NOTICE`, `THIRD-PARTY-LICENSES.md` and a text that says where the source code is. It SHALL have the labels `org.opencontainers.image.` `licenses`, `source`, `revision`, `version`, `base.name` and `base.digest`.

#### Scenario: Looking into an image
- **WHEN** somebody lists `/licenses` and the labels of a published image
- **THEN** the files are there, and the labels name the commit, the version and the base image with its digest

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

### Requirement: Signature
When the maintainers have consented to public signing, every published image SHALL be signed by digest with the identity of the workflow. The job SHALL run on a GitHub-hosted runner, SHALL get digests only, and no long-lived key SHALL exist.

#### Scenario: Verifying an image
- **WHEN** somebody verifies a published image for this repository's workflow
- **THEN** the verification succeeds, and it fails for an image with another digest

### Requirement: Source code of the base systems
For every package of an image's base system whose license is of the GPL, LGPL, AGPL, MPL, EPL or CDDL family or is unknown, the source image of the same release SHALL hold the source package of exactly that version. It SHALL have a list of every package with its images, license, version and file. A missing source SHALL stop the release and be named, unless a reviewed exception gives the reason.

#### Scenario: A package under the GPL
- **WHEN** a release's image contains a package under the GPL
- **THEN** the source image holds its source files, and their checksums match those of the distributor

#### Scenario: A package without a known license
- **WHEN** the SBOM names no license for a package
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
A nightly SHALL publish the same list, with each source package's exact version and its distributor's address, but not the files. Its images SHALL say in `/licenses` that they are test builds, where the list is, and that releases come with the source code.

#### Scenario: Somebody uses a nightly
- **WHEN** somebody reads `/licenses` in an image of a nightly
- **THEN** they find the list for that nightly, and each entry leads to the source package at its distributor

### Requirement: Check after publishing
After every nightly and release a job SHALL read each published image from Docker Hub without credentials and check the files, the labels, the SBOM, the provenance, the signature if images are signed, and, for a release, that the source image is complete, for a nightly the list. A missing part SHALL fail the run and be named.

#### Scenario: An image without an SBOM
- **WHEN** a published image has no SBOM
- **THEN** the check fails and names the image and what is missing

### Requirement: Documented for users
The README SHALL say how to read the SBOM, how to verify the signature if images are signed, and how to get the source code.

#### Scenario: Following the README
- **WHEN** somebody follows it with a published image
- **THEN** they get the SBOM and the source package of a chosen package
