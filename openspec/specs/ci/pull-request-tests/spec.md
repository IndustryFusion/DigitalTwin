# ci/pull-request-tests Specification

## Purpose
Defines which tests a pull request, a push to `main` and the nightly run, where they run, and how the paths a pull request changes select the shards of the K8s end-to-end test.

## Requirements

### Requirement: Components build side by side
`Build` SHALL lint, test and build each component in a job of its own, and these jobs SHALL run side by side. No component's job SHALL depend on another component's job or on its output.

#### Scenario: One component fails
- **WHEN** the shacl2flink tests of a pull request fail
- **THEN** the shacl2flink job of `Build` fails, and the jobs of all other components still run to their end and report their own result

### Requirement: Tests without a cluster run outside the K8s test
Tests that need no cluster SHALL run in `Build`, not in a K8s end-to-end test: linting and shell-checking the bats suites, and the suites that run scripts from the helm templates against a mocked `kubectl`. A K8s end-to-end test SHALL NOT repeat a test that `Build` runs.

#### Scenario: A lint failure needs no platform
- **WHEN** a pull request adds a bats suite that fails the shell check
- **THEN** `Build` fails, and no platform was installed to find it

#### Scenario: No test runs twice
- **WHEN** `K8s tests` runs
- **THEN** it does not run the shacl2flink lint, unit tests or KMS tests, which `Build` runs

### Requirement: Pull requests run the K8s test in shards
The K8s end-to-end suites of a pull request SHALL run on GitHub-hosted runners, split into shards that run side by side. Each shard SHALL install the full platform on a runner of its own and run its own suites against it. Every suite SHALL belong to exactly one shard. A new push to the pull request SHALL cancel the runs of its older head. Adding a label other than `e2e-all` SHALL neither start nor cancel a run.

#### Scenario: Shards run side by side
- **WHEN** a pull request selects two shards
- **THEN** both run at the same time, each on its own GitHub-hosted runner with its own full install, and the self-hosted runner is not used

#### Scenario: A suite without a shard
- **WHEN** a pull request adds a suite directory that no shard lists
- **THEN** `Build` fails, so no suite can silently drop out of the pull request tests

#### Scenario: A new push
- **WHEN** a commit is pushed to a pull request while the shards of its previous head still run
- **THEN** those runs are cancelled and the shards of the new head run

#### Scenario: Another label
- **WHEN** a label other than `e2e-all`, such as `spec-approved`, is added to a pull request while its shards run
- **THEN** the shards keep running, and no new run starts

### Requirement: Changed paths select the shards
The paths a pull request changes SHALL select the shards it runs. A path that a shard's components, charts or suites are built from SHALL select that shard, a path every install depends on SHALL select every shard except those that run for their own files only (`flink-ladder` and `flink-throughput`; the helmfile and the shared helm values also select `flink-throughput`, since they render its profile), and a path the cluster never runs SHALL select none.

#### Scenario: Agent change
- **WHEN** a pull request changes only files of the NGSI-LD agent
- **THEN** only the shard with the device connection suites runs

#### Scenario: Shared platform file
- **WHEN** a pull request changes the platform install scripts or another file every install depends on, other than the helmfile and the shared helm values
- **THEN** every shard runs except `flink-ladder` and `flink-throughput`

#### Scenario: The helmfile or the shared helm values
- **WHEN** a pull request changes `helm/helmfile.yaml` or `helm/values.yaml.gotmpl`
- **THEN** every shard runs except `flink-ladder`

#### Scenario: Change the cluster never runs
- **WHEN** a pull request changes only the SemForge SDK, the OPC UA tools or documentation
- **THEN** no shard runs and no platform is installed

### Requirement: The label `e2e-all` selects every shard
The label `e2e-all` SHALL select every shard.

#### Scenario: Every shard on request
- **WHEN** a pull request that selects no shard carries the label `e2e-all`
- **THEN** every shard runs, `flink-ladder` and `flink-throughput` included

### Requirement: The full K8s test
`K8s tests` SHALL run every suite on one full platform install on the self-hosted runner. It SHALL run in the nightly, when started by hand, and for a pull request with the label `e2e-full`. It SHALL NOT run for other pull requests or for pushes to `main`. Adding a label other than `e2e-full` SHALL neither start nor cancel it.

#### Scenario: Nightly
- **WHEN** the nightly runs
- **THEN** `K8s tests` runs every suite on the self-hosted runner, and images are pushed only if it passes

#### Scenario: Pull request without the label
- **WHEN** a pull request without the label `e2e-full` is opened or updated
- **THEN** `K8s tests` is skipped, and the K8s end-to-end shards its paths select run

#### Scenario: Pull request with the label
- **WHEN** the label `e2e-full` is added to a pull request
- **THEN** `K8s tests` runs every suite for it on the self-hosted runner

#### Scenario: Another label during the full run
- **WHEN** a label other than `e2e-full` is added to a pull request while its `K8s tests` run is in progress
- **THEN** that run keeps running, and no new run starts

#### Scenario: Push to main
- **WHEN** a pull request is merged into `main`
- **THEN** `Build` runs for the new `main`, and `K8s tests` does not

### Requirement: The watchdog judged against a deployed validation
The platform watchdog's end-to-end test SHALL also run while a validation statementset is deployed, in the pull request shard that deploys one and in the nightly full test. There it SHALL fail unless the statementset exists, the watchdog read the reset from Flink, and found a complete refresh of both Debezium connectors. A change to that test or to the watchdog's chart SHALL select that shard.

#### Scenario: Flink not reachable from the watchdog
- **WHEN** the watchdog can't read the validation job from Flink while the validation is deployed
- **THEN** the end-to-end test fails in that shard and in the nightly

#### Scenario: Validation deployed
- **WHEN** the validation is deployed and the watchdog reads the reset from Flink and finds a complete refresh of both connectors
- **THEN** the end-to-end test passes there

#### Scenario: A change to the watchdog's end-to-end test
- **WHEN** a pull request changes only the watchdog's end-to-end test
- **THEN** the shard with the platform suites and the shard that deploys the validation run

### Requirement: Build runs the SemForge page tests
The SemForge SDK job of `Build` SHALL run the SDK's tests that execute the editor pages' scripts in a headless browser, and SHALL fail when one of them fails or finds no browser. Outside CI these tests SHALL still be skipped, with their reason, when no browser is found.

#### Scenario: A page regression
- **WHEN** a pull request breaks the behaviour of an editor page's script, such as the count of entities shown
- **THEN** the SemForge SDK job of `Build` fails

#### Scenario: No browser in CI
- **WHEN** the SemForge SDK job of `Build` runs where no headless browser is found
- **THEN** the job fails, and no page test is reported as skipped

#### Scenario: No browser locally
- **WHEN** a developer runs the SDK's tests without a headless browser and without asking for one to be required
- **THEN** the page tests are skipped with the reason `no headless Chromium (set SEMFORGE_CHROME)`, and the other tests run

### Requirement: The high-throughput profile shard
K8s e2e SHALL have a shard `flink-throughput` that installs the platform with `install-platform.sh -e highthroughput-ci`, deploys the validation with the same helmfile environment, and runs shacl2flink's throughput target: the check that the job runs as the profile says, the scorpio end-to-end suite and the throughput smoke test. Every other shard SHALL install with the environment `default`.

#### Scenario: The shard's run
- **WHEN** the `flink-throughput` shard runs
- **THEN** it installs with `-e highthroughput-ci`, runs `make test-flink-throughput-e2e` with `HELMFILE_ENVIRONMENT` set to `highthroughput-ci`, runs none of the platform suites of the other shards, and fails when the profile check, the scorpio end-to-end suite or the throughput smoke test fails

#### Scenario: Another shard
- **WHEN** any other shard runs
- **THEN** it installs with the environment `default`

### Requirement: Paths that select the throughput shard
The `flink-throughput` shard SHALL run for changes to the profile's environment files, to its tests and record source, to the Flink chart, to the files that render the profile (`helm/helmfile.yaml`, `helm/helmfile-shacl.yaml` and `helm/values.yaml.gotmpl`) and to shacl2flink's `Makefile`, which holds its target `test-flink-throughput-e2e`, and with `e2e-all`. A change to another shared platform file or to shacl2flink's other files SHALL NOT select it.

#### Scenario: A change to the profile
- **WHEN** a pull request changes only `helm/environment/highthroughput.yaml`, `helm/environment/highthroughput-ci.yaml`, a suite of the throughput test or its record source
- **THEN** only the `flink-throughput` shard runs

#### Scenario: A change to the Flink chart
- **WHEN** a pull request changes only a template of the Flink chart
- **THEN** the shards `flink`, `flink-deploy` and `flink-throughput` run

#### Scenario: A change to the files that render the profile
- **WHEN** a pull request changes only `helm/helmfile.yaml` or `helm/values.yaml.gotmpl`
- **THEN** every shard runs except `flink-ladder`

#### Scenario: A change to the validation's helmfile or the shacl2flink Makefile
- **WHEN** a pull request changes only `helm/helmfile-shacl.yaml` or `semantic-model/shacl2flink/Makefile`
- **THEN** the shards `flink`, `flink-deploy` and `flink-throughput` run

#### Scenario: A change to the generator
- **WHEN** a pull request changes only a library file of shacl2flink
- **THEN** the shards `flink` and `flink-deploy` run, and `flink-throughput` does not

### Requirement: The profile tested in Build
`Build` SHALL render the Flink chart with each profile's environment and shell-check the throughput suites, without a cluster.

#### Scenario: The profile rendered in Build
- **WHEN** a pull request breaks the render of the Flink cluster for `default`, `highthroughput` or `highthroughput-ci`, or adds a throughput suite that fails the shell check
- **THEN** `Build` fails, and no platform was installed to find it
