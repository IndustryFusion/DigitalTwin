## Context

Nine images are published: eight from `docker-compose.yml` and Scorpio's. The K8s tests build them, push them to the cluster's registry and test them; the nightly then tags and pushes them to Docker Hub.

A prototype with `kafka-bridge` against a local registry (2026-12-17) showed:

| Question | Result |
|---|---|
| `docker buildx bake` with `docker-compose.yml`, SBOM and provenance | works without a change to the file; the SBOM has 1,252 packages, as many as our own syft run |
| `crane cp` to another repository | same digest, attestations kept |
| pull, tag and push, as today | attestations lost |
| `node:24` / `node:24-slim`, same 731 npm packages | Debian packages 413 / 88, compressed 491 / 161 MB, needed source packages 160 / 57, their size 914 / 254 MB |

Source packages needed for today's nine images, each counted once: 648.

| Distributor | Needed | Exact version found |
|---|---|---|
| Debian | 332 | all, at snapshot.debian.org; 1.9 GB |
| Ubuntu 22.04 (both Flink images) | 149 | all, at Launchpad |
| Red Hat UBI 9 | 138 | 135: public UBI repositories 76, Red Hat's source images 52, CentOS Stream's build system 7 |
| Alpine | 29 | three tried; the recipe must come from the exact commit, not from the branch |

Packages of the applications, from the same SBOMs, each version counted once:

| Kind | License asks for the source | syft knows no license |
|---|---|---|
| Jars | 64: each has a `-sources.jar` of its version at Maven Central | 747: 621 have one, 5 have only their description there, 121 aren't there under the name syft gives |
| Go modules in binaries such as `kubectl` | 0 | 455 |
| Python | 4 | 22 |
| npm | 1 (`jszip`, used under MIT) | 0 |

License texts: in `kafka-bridge` on `node:24-slim` all 88 Debian packages have their file `/usr/share/doc/<package>/copyright`, and the common license texts are there. The images on Ubuntu are complete as well. On UBI 37 of 148 packages have none of their own in Scorpio's image, 46 of 168 in the one of Debezium; most are parts of a package that has it. On Alpine none has.

These are lists and file headers; no complete set of files was downloaded yet.

## Decisions

- **BuildKit writes the attestations.** Alternative: attach our own SBOM with ORAS. BuildKit's are what `docker buildx imagetools` and scanners read, and they need no further tool. The scanner image is pinned by digest.
- **Copy by digest with `crane`.** Alternative: build again for Docker Hub; then the published image would not be the tested one.
- **Files and labels come in a last step on top of the finished image**, the same for all nine. Alternative: a named build context in every Dockerfile; plain `docker build`, as four tests and Makefiles use it, would fail without it, the pinned docker-compose doesn't know it, and Scorpio's Dockerfile isn't ours. Scorpio's image gets its own license (BSD-3-Clause, NEC) and commit.
- **`fuseki` moves from Alpine to Debian or Ubuntu**: Alpine's packages bring no license text at all (75 of 75), and a distributor less has to be covered.
- **No signature.** The maintainers decided on 2026-12-18 not to sign the images: every signature would be an entry in a public log for good. The digest of a published image is in the release's SBOM and in its provenance.
- **One source image for all nine**, `digitaltwin-sources:<version>`, each source file once, with a list in machine-readable form (`/sources/index.json`). Alternative: one per image; that repeats most files.
- **A layer per group of packages, 88 groups at most.** A hash of the package's name says which group it is in, so a changed package changes one layer and the others are taken over from the newest nightly, neither downloaded nor uploaded again. Whoever wants a source needs nothing but Docker: `docker create` and `docker cp`. The first plan, a layer per file, does not work with Docker: a nightly has about 1,400 source files, and Docker refuses an image of 140 layers ("max depth exceeded", measured; 100 work). Alternative: a layer per file, read with ORAS; that asks a second tool of the reader. The price: a changed package's whole group, about a ninetieth of the files, is fetched and uploaded again.
- **Our own script instead of BuildSourceImage**, which reads RPMs only, while three of the four distributors don't use them. It writes to the registry itself, layer by layer and the tag last, so that a runner never holds all sources at once and a failed run leaves no tag.
- **A nightly has its own source image, too** (decided by Marcel on 2026-12-20 after an outside audit of a nightly image). It is built in the same run as the images, by the same mechanism as for a release, and pushed only after the run is green. A night uploads only the groups of packages that changed; the others are layers Docker Hub has already. It is kept as long as the nightly's images, 30 days, and the weekly job deletes it with them. Alternative: only the list of the source packages with the distributors' addresses, which the audit found too little for images that are offered publicly.
- **Sources stay as long as the release's images are offered.** Who deletes an image's release deletes its source image last. Nothing deletes them automatically.
- **Flink stays on Ubuntu.** Flink and its Kubernetes operator publish no image on another base, and theirs have a Java runtime only. Building Flink's image ourselves on Alpine would put its native libraries (RocksDB, jemalloc) on another C library. What can go is ours: `flink-sql-gateway` installs compilers and builds Python in the shipped image; that moves to a build stage.
- **An unknown license counts as needing the source.** syft knows no license for 123 of the 413 Debian packages of `node:24`, binutils and gcc among them.
- **Exact version or failure.** A package whose source is not found at its exact version fails the job by name. An exception needs an entry with a reason in a file in the repository, reviewed like any change. Newer base images come first.
- **For jars, Go modules, Python and npm, the license is looked up first** where they are published, since syft misses it in most jars. Only what is still unknown then counts as needing the source. Otherwise hundreds of Apache-2.0 jars would be collected for nothing.
- **A nested or renamed jar is resolved to the project it comes from**, by a table in the repository, reviewed like the exceptions. Alternative: skip what Maven Central doesn't know under its name; that would leave something out silently.
- **License texts stay where the distributor puts them**; what is missing there goes to `/licenses/packages`. The check knows the place for each distributor.
- **The label `licenses` has `Apache-2.0`, the license of our part.** An image is more than that; the label can't list hundreds of packages. `/licenses` and the SBOM have the rest, and the text in `/licenses` says so.
- **Nightlies are offered for 30 days.** Their list leads to distributors that may drop a version later. A job deletes older ones; it needs the maintainers' consent first, since it deletes on Docker Hub.
- **Smaller bases come first**, so that the sources are never collected for what we stop shipping.

## Open questions

- **Does k3d run an image with attestations?** The K8s e2e on the Pull Request of point 3 answers it, before anything is published.
- **Three Red Hat packages** (cups, java-21-openjdk, shadow-utils) were found nowhere at their exact version. They come from bases on RHEL 9.4 and 9.5. Point 2 updates the bases; what is left then is listed again.

- **Images that are published already.** On 2026-12-17 the nine repositories had 5,429 tags on Docker Hub: 5,324 of nightlies, 87 of releases, 18 others, the oldest of February 2022. The maintainers decide:
  1. Delete the nightlies older than 30 days, and keep the releases that are still supported, with their sources collected afterwards. An installation that uses an old nightly can't pull it any more.
  2. Delete the old releases as well. The least to look after, but an installation of an old release can't be repeated.
  3. Collect the sources of everything. Whether the distributors still have everything since 2022 is not checked, and it is the most work for images nobody should use.
  4. Leave them. Nothing to do, and the obligation stays open.

The maintainers decided in their meeting of 2026-12-18: on Docker Hub stay only the nightlies of the last 30 days, the releases `v0.9` and `v0.10` with their suffixes, `latest` and `nightly`; every other tag of the nine repositories goes. A manual workflow (`docker-hub-tags.yaml`) lists first, per repository, what it would delete and what it keeps with the reason. A second run deletes exactly what that list marks, and a run of its own the tags that are neither nightly nor release. It takes the first run's id, refuses other repositories, and judges each tag again before it deletes it. Every week it deletes the nightlies older than 30 days.

- **`latest` is the newest release, `nightly` the newest nightly** (decided by Marcel on 2026-12-22). From 1.0 on a release moves `latest`, a release candidate never does, and every nightly moves `nightly`. Before, `latest` was the newest nightly: whoever pulled `latest` got a test build.
- **The Docker Hub pages come from the repository.** One template in `images/hub/` with a part per image says what the image is, its GitHub repository (the `org.opencontainers.image.source` label), the license, where the sources are, the supported tags and where to get help. Writing them by hand on Docker Hub would drift from the repository and couldn't be reviewed. A workflow renders them and sets the short and the full description through Docker Hub's API, with the token the release workflow pushes with: on every release and when started by hand. The license part is per image and says what is true and nothing more: first the main component and its license where the image is mainly third-party software (Scorpio, BSD-3-Clause, by NEC; Keycloak, Apache-2.0; Kafka Connect on Strimzi with Debezium, Apache-2.0; Apache Jena Fuseki and Apache Flink, Apache-2.0), then what this repository adds, under Apache-2.0, then that the image contains other software under its own licenses, listed in `/licenses` and in the SBOM. It gives no legal advice.

## Risks

- Tools missing in slim images: the K8s e2e shards run with them before the merge.
- Size: the first upload of the sources is up to some gigabytes; later ones only what is new.
- A distributor is unreachable: the job fails and can be run again; for a release it runs before the images are published, so that no release is out without its sources.

## For the person who confirms the result

They need to see: one published image with `/licenses` and labels; its SBOM; the list of the source image with every package, its license, version and file; the exceptions with their reasons; a passing check; and what is out of scope above.
