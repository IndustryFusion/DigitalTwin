## 1. Files

- [x] 1.1 `LICENSE`, `NOTICE`, `THIRD-PARTY-LICENSES.md`; references to the old names changed (`test/bats-unit/third-party-licenses.bats`)

## 2. Generation

- [x] 2.1 Generator and comparison, with unit tests (`third-party-licenses.bats`)
- [x] 2.2 Pull request script, with unit tests against a stand-in for GitHub (`third-party-licenses-pr.bats`)
- [x] 2.3 License scan, SBOM and nightly workflows; a test of their rights

- [x] 2.4 Release files: script with unit tests against a stand-in for GitHub (`release-files.bats`), `release.yaml`

## 3. Checks

- [x] 3.1 A manual run on the branch: report, file and SBOMs of the repository and of the nine images; no pull request without a change (run 50139746598)
- [x] 3.2 A manual run with a changed file: the pull request opens (#1521, run 50141158516), a second run leaves it alone (run 50142546546); it is closed and its branch deleted
- [ ] 3.3 The first nightly on `main`
- [x] 3.4 The release script on a fork: refused without a release; a draft release that lacked files got them, a second run changed nothing; the draft is deleted
- [ ] 3.5 The files of the first real release (`v1.0.0-rc1`)
