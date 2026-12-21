# Licenses of this image

This image is published by IndustryFusion DigitalTwin, https://github.com/IndustryFusion/DigitalTwin, which builds it from another project. The label `org.opencontainers.image.source` names that project, `org.opencontainers.image.revision` its commit.

- **The project itself** is under the license in `LICENSE` in this directory. Its source code is the project at that commit.
- **The libraries of the project**, the jars of its application, are listed in `THIRD-PARTY-LICENSES.md` with the version and the license each jar declares. `NOTICE` holds the notices those jars carry, each once, after the jars that carry it. Both files are written when the image is built, from the jars in it.
- **The base image** is named in the labels `org.opencontainers.image.base.name` and `org.opencontainers.image.base.digest`. Its software is under licenses of its own, among them the GPL and the LGPL. Debian and Ubuntu keep the texts in `/usr/share/doc/<package>/copyright`, Red Hat in `/usr/share/licenses`.

The label `org.opencontainers.image.licenses` names the license of the project only.

## Source code

<!-- sources: the build puts the text for the image's tag here -->
Each published image names its source image here: `ibn40/digitaltwin-sources`, with the same tag as the image, and how to copy a package's source out of it with Docker.
<!-- /sources -->

Questions about the licenses: open an issue at the address above.
