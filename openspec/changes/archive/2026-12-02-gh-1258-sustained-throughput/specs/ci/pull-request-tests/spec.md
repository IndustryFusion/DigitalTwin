# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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

### Requirement: The label `e2e-all` selects every shard
The label `e2e-all` SHALL select every shard.

#### Scenario: Every shard on request
- **WHEN** a pull request that selects no shard carries the label `e2e-all`
- **THEN** every shard runs, `flink-ladder` and `flink-throughput` included
