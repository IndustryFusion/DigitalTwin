# E2E tests

This folder contains the needed script for the github E2E tests.
`prepare-platform.sh`: Script to setup the Ubuntu 20.04 VM and install all needed packages and tools. This script is used to set every VM of a github hosted runner and has to be executed manually when a self-hosted github runner is used.
`prepare-platform-for-self-hosted-runner.sh`: In case of a self-hosted github runner this is used for the local setup. Self-hosted runners cannot use `prepare-platform.sh` above because it does not allow `sudo` operations.
`prepare-platform-for-github-runner.sh`: Prepares a GitHub-hosted runner without prompting: `images` installs what building the platform images needs, `cluster` the tools of the install and the suites plus the k3d cluster (two agents) with its local registry. Used by the `K8s e2e` workflow, which runs the suites of a Pull Request in shards (`.github/scripts/e2e-shards.sh` lists them and selects them from the changed paths).
`build-local-platform.sh` builds every image with one `docker buildx bake` on a BuildKit builder of its own (`platform-builder.sh`), from the bake file `platform-bake.py` writes: each image with `/licenses`, the labels, an SBOM and a provenance record, pushed to the cluster's registry and not to the local docker store. `platform-images.sh`: `save` writes those images, whole, into one archive, `load` pushes such an archive's images to the local registry (both with `skopeo`); `K8s e2e` builds the images once and every shard loads them. The nightly and the release publish them with `.github/scripts/publish-with-sources.sh`: first the source image `digitaltwin-sources` with the same tag, then the images, digest for digest (`publish-images.sh`). `IMAGE_TAG` is the tag they will be published under; the README in `/licenses` names the source image by it.
`wait-for-flink-jobs.sh`: Waits until every running Flink job runs all its tasks, and fails if a job runs twice; the core services report as deployed while their tasks still deploy, so `K8s e2e` waits for it before a shard's suites.
`setup-local-ingress.sh`: For local testing the `/etc/hosts` file has to be changed to resolve `keycloak.local`, `alerta.local`, `ngsild.local`, `pgrest.local`, `fuseki.local` and `xana.local` (XANA's operator client returns there after the sign-in) to the respective K8s ingresses; the script also makes the cluster's CoreDNS answer them. A second run replaces its line in `/etc/hosts` instead of adding another.

[`bats/`](bats/README.md): This directory contains the [bats-detik](https://github.com/bats-core/bats-detik) and [bats-core](https://github.com/bats-core/bats-core) based tests.
[`bats-unit/`](bats-unit): bats suites that need no cluster (scripts from the helm templates against a mocked `kubectl`, the shard selection); they run in the `Build` workflow. `setup_suite.bash` keeps every one of them away from a cluster: without a stand-in, `kubectl` and a `helm` that would reach one are refused, and `KUBECONFIG` is an empty file.

# Setup self-hosted runner for github

The main difference between a self-hosted and a github hosted runner is the fact that the github-hosted runner provides a clean VM for every test and the self-hosted provides always access to the same VM. Therefore the self-hosted VM needs to be prepare initially and then only tasks related to the concrete tests can be executed. For security reason nothing can be executed with `root` rights or `sudo`.

Self-Hosted-Runners can be added to github as describe [here](https://docs.github.com/en/actions/hosting-your-own-runners/about-self-hosted-runners). The VM which is added needs to fullfill the follwing:

1. The user under which the runner is installed must not be `root` and must not have password-less `sudo` rights.
2. A `root` user must install `prepare-platform.sh` with the env variable `SELF_HOSTED_RUNNER` set, i.e.

   ```
   # SELF_HOSTED_RUNNER=true bash ./prepare-platform.sh
   ```
3. The environment variable `SELF_HOSTED_RUNNER` must be set in the github actions workflow.
4. The tag `private` must be set for the self hosted runner, so that it is selected for the E2E test
5. The user which owns the runner must be part of following groups: `docker`, `runner`, e.g. by exeuting

   ```
   sudo usermod -a -G docker ${USER}
   sudo usermod -a -G runner ${USER}
   ```
