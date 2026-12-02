# helm/high-throughput-profile Specification

## Purpose
Defines the opt-in high-throughput deployment profile of the platform: the helmfile environments that run the SHACL validation job on the HashMap state backend with one slot per TaskManager, how the platform and the validation are installed with a profile, what the profile guarantees about throughput, and that the platform installs exactly as before without it.

## Requirements

### Requirement: The profile's environments
`helm/helmfile.yaml` and `helm/helmfile-shacl.yaml` SHALL both declare the environments `highthroughput` and `highthroughput-ci`. `highthroughput` SHALL be an overlay on the default environment's values; `highthroughput-ci` SHALL be an overlay on `highthroughput`, sized for a GitHub-hosted runner with 4 vCPU and 16 GB.

#### Scenario: Both helmfiles
- **WHEN** the environments of `helm/helmfile.yaml` and `helm/helmfile-shacl.yaml` are listed
- **THEN** both list `default`, `highthroughput` and `highthroughput-ci`, and each profile environment reads the default environment's values first

### Requirement: The profile's values
With `highthroughput`, the validation job SHALL run on the HashMap state backend with no RocksDB option, take full checkpoints every 60 s and run at a parallelism of 2, and the TaskManagers SHALL have one slot, a process size of 4000m, a request of 2 CPU and 280m managed memory.

#### Scenario: highthroughput
- **WHEN** the Flink cluster and the validation statementset are rendered with `highthroughput`
- **THEN** the statementset sets the HashMap backend, a checkpoint interval of 60 s, a parallelism of 2 and no RocksDB option; the cluster sets one slot per TaskManager, 4000m, 2 CPU, 280m managed memory and no RocksDB option

### Requirement: The profile sized for a hosted runner
With `highthroughput-ci`, the validation job SHALL run as with `highthroughput`, and the TaskManagers SHALL instead have a process size of 1792m, a request of 0.5 CPU with a limit of 2 CPU, and 128m managed memory.

#### Scenario: highthroughput-ci
- **WHEN** the Flink cluster is rendered with `highthroughput-ci`
- **THEN** each TaskManager has one slot, 1792m, a CPU request of 0.5 with a limit factor of 4 and 128m managed memory, and the statementset is that of `highthroughput`

#### Scenario: The deployed job
- **WHEN** the platform and the validation are deployed with `highthroughput-ci`
- **THEN** the running validation statementset sets the HashMap backend with no RocksDB option and parallelism 2, its job checkpoints every 60 s and completes a full checkpoint, and every TaskManager has one slot

### Requirement: The maximum parallelism follows the validation's parallelism
The Flink cluster's maximum parallelism SHALL be 4, or the validation's parallelism if that is higher, so that a running validation keeps the key groups of its state.

#### Scenario: The default parallelism
- **WHEN** the Flink cluster is rendered with the default environment
- **THEN** its maximum parallelism is 4

### Requirement: One build serves every profile
The validation's state backend SHALL be chosen when the shacl chart is rendered, from the helm value `flink.stateBackend`, so that one compiled package deploys with every profile.

#### Scenario: The same package, two profiles
- **WHEN** one compiled package is rendered with `default` and with `highthroughput`
- **THEN** the first statementset sets the RocksDB settings and the second the HashMap ones

### Requirement: The default profile is unchanged
Without a profile, the platform SHALL install with the default environment, and the Flink cluster SHALL render as before this change apart from the TaskManager's allocator: the RocksDB options, three slots per TaskManager, 2500m, 1 CPU, Flink's own share of managed memory, no CPU limit factor and a maximum parallelism of 4.

#### Scenario: The default render
- **WHEN** the Flink cluster is rendered without a helmfile environment
- **THEN** it sets the RocksDB options, three slots, 2500m, 1 CPU, a maximum parallelism of 4, no CPU limit factor and no managed memory size, as before

### Requirement: The default statementset is that of a RocksDB build
The validation statementset rendered with the default environment SHALL be exactly the one a build for RocksDB alone writes, at the default parallelism, so that choosing the backend at render time changes no fingerprint of a default deployment.

#### Scenario: The default statementset
- **WHEN** the validation statementset is rendered with the default environment, with and without checkpointing
- **THEN** it equals the statementset with the RocksDB settings that a build for RocksDB alone writes

#### Scenario: Install without a profile
- **WHEN** `install-platform.sh` runs without `-e` and without `HELMFILE_ENVIRONMENT`
- **THEN** it installs with the environment `default`

### Requirement: Installing with a profile
`install-platform.sh` SHALL take the helmfile environment with `-e`, else from `HELMFILE_ENVIRONMENT`, else `default`. It SHALL check the name against the environments of `helm/helmfile.yaml` before it installs anything, and SHALL export it as `HELMFILE_ENVIRONMENT`, so that every helmfile call of the run, also in child scripts, uses the same values.

#### Scenario: An unknown environment
- **WHEN** `install-platform.sh -e` names an environment that `helm/helmfile.yaml` does not declare
- **THEN** it exits with a non-zero status before installing anything, naming the unknown environment and the known ones

#### Scenario: The environment from the variable
- **WHEN** `install-platform.sh` runs without `-e` while `HELMFILE_ENVIRONMENT` is `highthroughput`
- **THEN** it installs with `highthroughput`

### Requirement: The profile keeps up with sustained traffic
Deployed with `highthroughput-ci`, the validation SHALL read 400 attribute records/s for 120 s and catch up with the end of the attributes topic within 180 s after the load, without failing over, and a violation published after the load SHALL reach `iff.alerts.bulk` within 60 s after the backlog was read. The results of the scorpio end-to-end suite SHALL be the same as with the default profile.

#### Scenario: The load
- **WHEN** 400 attribute records/s are written to `iff.ngsild.attributes` for 120 s, on 200 entities of the e2e package
- **THEN** the job's reader of the topic reaches its end within 180 s after the load, the job did not fail over, and a violation published afterwards raises its alert in `iff.alerts.bulk` within 60 s after the backlog was read

#### Scenario: The scorpio end-to-end suite
- **WHEN** the scorpio end-to-end suite runs against the validation deployed with `highthroughput-ci`
- **THEN** it passes as it does with the default profile
