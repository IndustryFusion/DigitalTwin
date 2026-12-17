## Why

`NOTICE` and `Notice.md` held FOSSA reports of 2024 and 2025, not a notice, and no release or nightly has a software bill of materials (SBOM). The licence obligations of the 1.0 release need both, and kept up to date (#1421, decision of 2026-12-17).

## What Changes

- `LICENCE` becomes `LICENSE`. `NOTICE` is short and maintained by hand. `THIRD-PARTY-LICENSES.md` is generated from FOSSA's report, with a part maintained by hand; it replaces `Notice.md`.
- The nightly and a manual start of the license scan generate that file and propose it in a pull request when it says something new.
- They also write SBOMs of the repository and of the images, as artifacts.
- The release workflow adds the SBOMs and the license files to the GitHub release of its tag.

## Capabilities

### New Capabilities
- `ci/third-party-licenses`: the license files, how they are generated, and the SBOMs.

### Modified Capabilities

None.

## Impact

- `.github/workflows/license-scan.yaml`, `nightly.yaml`, new `sbom.yaml`; two scripts in `.github/scripts`.
- One job gets the right to write to the repository: it pushes one fixed branch and opens a pull request. It never merges.
- One job of `release.yaml` gets the right to write, to add files to a release.
- Not part of it: license headers, XANA.
