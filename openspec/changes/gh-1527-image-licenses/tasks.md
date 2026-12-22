Every script comes with unit tests that fail without it. The end-to-end test of points 1 to 3 is the K8s e2e with the new images, that of points 4 and 5 the check of really published images.

## 1. Files and labels

- [ ] 1.1 `/licenses` and the labels in all nine images, in a last step of the platform build. Verified: Build inspects every image it makes; the K8s e2e reads the files in the running containers.
- [ ] 1.2 The license text of every package of the base systems and of the jars. Verified: the same test, with a package whose text was removed.

## 2. Base images

- [ ] 2.1 `kafka-bridge` and `flink-services-operator` on slim images; the tools a chart or a test needs are named. Verified: the K8s e2e shards that use them.
- [ ] 2.2 `flink-sql-gateway` builds Python in a build stage; the compilers leave the shipped image. Verified: the K8s e2e shards of Flink.
- [ ] 2.3 `fuseki` on a Debian or Ubuntu base. Verified: the K8s e2e shards with Fuseki.
- [ ] 2.4 Current releases of the bases on RHEL 9.4 and 9.5, where the component allows it. Verified: the same shards; the packages without a source are listed again.

## 3. SBOM and provenance

- [ ] 3.1 The platform build writes both, for Scorpio too, with the scanner pinned by digest. Verified: the SBOM has the packages that syft finds by itself.
- [ ] 3.2 k3d runs the images. Verified: the K8s e2e on GitHub's runners.
- [ ] 3.3 The nightly and the release copy by digest. Verified: a copy between two registries in Build keeps digest and attestations.

## 4. Source code

- [ ] 4.1 The script for Debian, Ubuntu, Red Hat, Alpine, Maven, Go, Python and npm, with the look-up of licenses, the list, the table of renamed jars and the exceptions. Verified: unit tests with recorded answers; a run over all nine images.
- [ ] 4.2 The source image of every nightly and every release, built in the run of its images and pushed only after the run is green. Its script is `.github/scripts/source-image.py`; the nightly and the release run it before they push the images. Verified: a package's files are copied out of it with Docker and compared with the distributor's checksums.

## 5. Check and documentation

- [ ] 5.1 The check after publishing. Verified: it fails for an image of before this change and names what is missing.
- [ ] 5.2 A manual workflow lists the tags it would delete (all but the nightlies of the last 30 days, `v0.9`, `v0.10`, `latest` and `nightly`) and those it keeps with the reason; a second run deletes. Verified: the list is looked at by the maintainers before the second run.
- [ ] 5.3 Every week the same workflow deletes the nightlies older than 30 days on its own, with their source images, never a release, with the list of what it deleted (decided by Marcel on 2026-12-18). Verified: the first weekly run's list.
- [ ] 5.4 The README in `/licenses` names the image's source image and how to get a package's source from it. Verified: followed with an image of a nightly.
- [ ] 5.5 What the person with legal responsibility needs, put together. Marcel confirmed the license work on 2026-12-18 ("I confirm the license work legal"); recorded in #1527.

## 6. Docker Hub pages

- [x] 6.1 The texts in `images/hub/`: one template, a part per image; what it is, its repository, the license per image (main component and its license, what this repository adds under Apache-2.0, `/licenses` and the SBOM), the sources, the supported tags, help. Verified: a unit test renders all nine, and the page of the source image, and checks each part, the license part of each image included.
- [ ] 6.2 A workflow sets short and full description through Docker Hub's API on every release and by hand. Verified: a unit test against a stand-in for the API; a run by hand, read back from Docker Hub.
- [ ] 6.3 The check after publishing (5.1) compares the published pages with the rendered texts. Verified: it fails for a page that differs.
