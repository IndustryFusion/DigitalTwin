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

These are lists and file headers; no complete set of files was downloaded yet.

## Decisions

- **BuildKit writes the attestations.** Alternative: attach our own SBOM with ORAS. BuildKit's are what `docker buildx imagetools` and scanners read, and they need no further tool. The scanner image is pinned by digest.
- **Copy by digest with `crane`.** Alternative: build again for Docker Hub; then the published image would not be the tested one.
- **Files reach the images through a named build context** of the repository's root, since most images build from their own folder.
- **The signing job runs on a GitHub-hosted runner** and gets only the digests. The self-hosted runner never holds an identity token. The job starts only after the digests are checked to be the ones that were pushed.
- **One source image for all nine**, `digitaltwin-sources:<version>`, each source file once as a layer of its own, with a list in machine-readable form. Alternative: one per image; that repeats most files. Files that Docker Hub has already are not uploaded again.
- **Our own script with ORAS instead of BuildSourceImage**, which reads RPMs only, while three of the four distributors don't use them.
- **A nightly has the list, not the files.** Sources of some gigabytes for every night are out of proportion. Its images say: this is a test build; here is the list of the source packages with their versions and the distributors' addresses; releases come with the files. The person with legal responsibility has to confirm this, or the nightlies go to a registry that isn't public.
- **Sources stay as long as the release's images are offered.** Who deletes an image's release deletes its source image last. Nothing deletes them automatically.
- **Flink stays on Ubuntu.** Flink and its Kubernetes operator publish no image on another base, and theirs have a Java runtime only. Building Flink's image ourselves on Alpine would put its native libraries (RocksDB, jemalloc) on another C library. What can go is ours: `flink-sql-gateway` installs compilers and builds Python in the shipped image; that moves to a build stage.
- **An unknown license counts as needing the source.** syft knows no license for 123 of the 413 Debian packages of `node:24`, binutils and gcc among them.
- **Exact version or failure.** A package whose source is not found at its exact version fails the job by name. An exception needs an entry with a reason in a file in the repository, reviewed like any change. Newer base images come first.
- **Smaller bases come first**, so that the sources are never collected for what we stop shipping.

## Open questions

- **Signing writes to a public log for good.** According to Fulcio's documentation an entry names the repository, the workflow, commit, branch or tag, the run, its trigger and the kind of runner, but no person. The maintainers decide before the first signature. Without their consent point 4 is left out, and the check doesn't ask for a signature.
- **Does k3d run an image with attestations?** The K8s e2e on the Pull Request of point 3 answers it, before anything is published.
- **Three Red Hat packages** (cups, java-21-openjdk, shadow-utils) were found nowhere at their exact version. They come from bases on RHEL 9.4 and 9.5. Point 2 updates the bases; what is left then is listed again.

## Risks

- Tools missing in slim images: the K8s e2e shards run with them before the merge.
- Size: the first upload of the sources is up to some gigabytes; later ones only what is new.
- A distributor is unreachable: the job fails and can be run again; for a release it runs before the images are published, so that no release is out without its sources.

## For the person who confirms the result

They need to see: one published image with `/licenses` and labels; its SBOM; the list of the source image with every package, its license, version and file; the exceptions with their reasons; a passing check; and what is out of scope above.
