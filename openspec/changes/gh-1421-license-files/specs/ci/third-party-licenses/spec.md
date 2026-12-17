## ADDED Requirements

### Requirement: The license files
The repository SHALL have `LICENSE`, a `NOTICE` maintained by hand with the copyright holders and the notices third-party files in the repository require, and `THIRD-PARTY-LICENSES.md` with the copyright notices and license texts of third-party components.

#### Scenario: Old names
- **WHEN** a file outside the archived changes refers to `LICENCE` or `Notice.md`
- **THEN** a test in Build fails

### Requirement: Generated third-party licenses
`THIRD-PARTY-LICENSES.md` SHALL be generated from FOSSA's report of the repository. The part between its two markers SHALL be maintained by hand and be carried over unchanged. A report that is missing, empty or incomplete SHALL fail the job, and no file SHALL be written.

#### Scenario: The part by hand
- **WHEN** the file is generated again
- **THEN** the part between the markers is the same, byte for byte

#### Scenario: A report that is cut off
- **WHEN** the report lists more components than it describes
- **THEN** the job fails and the file stays as it was

### Requirement: A pull request for a real change
The nightly and a manual start SHALL open a pull request with the new file when it differs from the committed one in more than the date and the revision, or update the open one. One job alone SHALL have the right to write. It SHALL push one fixed branch, only with a commit that changes this file alone. It SHALL NOT merge or push to `main`.

#### Scenario: Nothing new
- **WHEN** the report differs in its date and revision only
- **THEN** no pull request is opened and no branch is pushed

#### Scenario: A new component
- **WHEN** the report names a component the committed file does not
- **THEN** a pull request proposes the new file and names the component and its licenses

### Requirement: Software bills of materials
The nightly SHALL write an SPDX SBOM of the repository and of each image it pushed, as artifacts of its run. A manual start SHALL write that of the repository and of the images it names. An SBOM without packages SHALL fail the job.

#### Scenario: An image of the nightly
- **WHEN** the nightly pushed an image
- **THEN** its run has an artifact with the SBOM of that image

### Requirement: License failures are told apart
No test and no image SHALL wait for the license jobs. When one fails, its name and an annotation SHALL say that it is the licenses and not a test.

#### Scenario: FOSSA is down
- **WHEN** the scan fails in the nightly
- **THEN** the tests run and the images are pushed as usual, and the annotation names the license scan
