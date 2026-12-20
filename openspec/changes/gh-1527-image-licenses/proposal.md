Issue: #1527

## Why

Each published image says itself what is in it, under which licenses, how it was built, and where the source code of what asks for it is: license files and labels in the image, an SBOM and the provenance attached to it, and the exact sources of a release next to its images. Part of the license obligations of 1.0, the first official release of the platform (#1399, #1421).

## What Changes

1. **Files and labels**: every image has `/licenses` and the standard labels.
2. **Smaller base images**: `-slim` where possible, and current releases of the others.
3. **SBOM and provenance attached to the image**: written by BuildKit while it builds. The image that was tested is published by digest, with both.
4. **Source code**: the exact source of every package whose license asks for it, of the base systems and of the applications, in one shared source image per nightly and per release (`digitaltwin-sources:nightly-<date>`, `digitaltwin-sources:<version>`), pushed only after the images' run is green. A nightly's source image is deleted with its images.
5. **A check after publishing**: it reads the images as a stranger would and fails when a part is missing.
6. **The Docker Hub pages**: each image's page says what it is, its license, where the source code is, which tags are supported and where to get help. This comes after point 4, whose source image the pages name.

Each point is a Pull Request of its own, in this order. The images are not signed: the maintainers decided so on 2026-12-18.

## Out of Scope

- The source code of our own components: it is in the repository. #1519 covers the notices in `CoreServices.jar`.
- What happens to the images that are published already: the maintainers decide, `design.md` has the choices.
- Images we install but don't publish, such as those of Kafka, PostgreSQL or EMQX.
- XANA-AI-PDT.
- Other platforms than linux/amd64.

## Impact

- New: the texts of the Docker Hub pages in `images/hub/`, and a workflow that sets them.

- `docker-compose.yml`, every Dockerfile, `test/build-local-platform.sh`, `test/platform-images.sh`, `nightly.yaml`, `release.yaml`, `sbom.yaml`, new scripts under `.github/scripts`.
- The Scorpio image is built from its own repository. It gets the same through this repository's build.
- No contract between components changes.
- New on Docker Hub: attestations and an image `digitaltwin-sources`. Deleted on Docker Hub, after the maintainers have seen the list: nightlies older than 30 days, and releases from before 2025 that nothing supported needs.
