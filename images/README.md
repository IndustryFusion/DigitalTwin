# Licenses of this image

This image is part of IndustryFusion DigitalTwin, https://github.com/IndustryFusion/DigitalTwin. The labels `org.opencontainers.image.version` and `org.opencontainers.image.revision` name the version and the commit.

- **Our part** is under the Apache License 2.0: `LICENSE` and `NOTICE` in this directory. Its source code is the repository at that commit.
- **Libraries our components use** are listed in `THIRD-PARTY-LICENSES.md`, with their copyright notices and license texts.
- **Parts inside packages**, where an image has such: `BUNDLED-AND-DUAL-LICENSES.md` names what some packages carry inside them (a runtime library in a Python wheel, an API inside a jar) and, where a part offers two licenses, the one we take; the texts it names are beside it.
- **The base image** is named in the labels `org.opencontainers.image.base.name` and `org.opencontainers.image.base.digest`. Its software is under licenses of its own, among them the GPL and the LGPL. Debian and Ubuntu keep the texts in `/usr/share/doc/<package>/copyright`, Red Hat in `/usr/share/licenses`.

The label `org.opencontainers.image.licenses` names the license of our part only.

## Source code

<!-- sources: the build puts the text for the image's tag here -->
Each published image names its source image here: `ibn40/digitaltwin-sources`, with the same tag as the image, and how to copy a package's source out of it with Docker.
<!-- /sources -->

Questions about the licenses: open an issue at the address above.
