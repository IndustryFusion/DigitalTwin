Every script comes with unit tests that fail without it. The end-to-end test of points 1 to 3 is the K8s e2e with the new images, that of points 4 to 6 the check of really published images.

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

## 4. Signature

- [ ] 4.1 The maintainers' consent, with what the public log shows. Verified: recorded in #1527.
- [ ] 4.2 The signing job. Verified: the first nightly's images verify, another digest doesn't.

## 5. Source code

- [ ] 5.1 The script for Debian, Ubuntu, Red Hat, Alpine, Maven, Go, Python and npm, with the look-up of licenses, the list, the table of renamed jars and the exceptions. Verified: unit tests with recorded answers; a run over all nine images.
- [ ] 5.2 The source image of a release, before its images are published, and the list of a nightly. Verified: a package's files are fetched from it and compared with the distributor's checksums.

## 6. Check and documentation

- [ ] 6.1 The check after publishing. Verified: it fails for an image of before this change and names what is missing.
- [ ] 6.2 Nightlies older than 30 days are deleted, after the maintainers' consent. Verified: a list of what would be deleted is looked at first.
- [ ] 6.3 The maintainers' decision on the images that are published already. Verified: recorded in #1527, and carried out.
- [ ] 6.4 The README. Verified: followed with an image of a nightly.
- [ ] 6.5 What the person with legal responsibility needs, put together; their answer is recorded in #1527.
