## Context

FOSSA scans the repository already. Its report comes as markdown on our plan; the JSON form needs a paid one. Two reports of one commit are the same byte for byte.

## Decisions

- **The generator knows nothing of this repository**: name and address are arguments, so that XANA can use it unchanged.
- **The part by hand lives in the generated file**, between two markers. Without the markers the generator refuses to write, so the part can't get lost.
- **Only the date and the revision are ignored** when two files are compared. A changed text alone is a change.
- **E-mail addresses of package maintainers are left out.** They are no copyright notices, and they change without a new version.
- **Three jobs**: the scan has FOSSA's key and reads; the generation has neither key nor write access; the proposal may write and has no key. The proposal checks that its commit changes the one file before it pushes.
- **`update` excludes `ref`**: the job that writes never works on a pull request's code.
- **No job waits for the licenses.** A failure marks the nightly as failed, with an annotation that it is the licenses and not a test.
- **SBOMs**: GitHub's dependency graph for the repository, syft for each image the nightly pushed. After a failed test nothing is pushed, and only the repository's SBOM is written.

- **The release job only adds files.** Releases are published by hand on GitHub, which creates the tag and starts the workflow, so the release exists by then. A tag pushed without a release fails with what to do.

## Risks

- FOSSA calls the markdown form subject to change. The generator checks the sections and the number of components and fails instead of writing a wrong file.
- A pull request opened by a workflow starts no checks; its text says how to start them.
