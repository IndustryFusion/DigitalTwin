## 1. Files

- [x] 1.1 `LICENSE`, `NOTICE`, `THIRD-PARTY-LICENSES.md`; references to the old names changed (`test/bats-unit/third-party-licenses.bats`)

## 2. Generation

- [x] 2.1 Generator and comparison, with unit tests (`third-party-licenses.bats`)
- [x] 2.2 Pull request script, with unit tests against a stand-in for GitHub (`third-party-licenses-pr.bats`)
- [x] 2.3 License scan, SBOM and nightly workflows; a test of their rights

## 3. Checks

- [ ] 3.1 A manual run on the branch: report, file and SBOMs; no pull request without a change
- [ ] 3.2 A manual run with a changed file: the pull request opens; a second run leaves it alone; it is closed and its branch deleted
- [ ] 3.3 The first nightly on `main`
