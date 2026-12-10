# contracts/kms-deployer Specification

## Purpose
Defines the KMS deployer: the one way a KMS package is deployed to or undeployed from the platform as a validation, or its main model imported into the context broker, as a Kubernetes Job that make, CI and a GUI backend start alike. It fixes how a caller hands over the package, the parameters, the result, the logs and exit codes, that one run per target is active at a time, and the rights of the Job and of its callers.

## Requirements

### Requirement: A Job with a target and an action
The platform SHALL provide a Job template, in the ConfigMap `kms-deployer-job` of the platform's namespace, that runs the KMS deployer image with a target, an action of that target and an optional dry run. The target `validation` SHALL take `deploy` (replace the validation by the package) or `undeploy` (no package); the target `model` SHALL take only `import` (`kms-deployer/model-import`).

#### Scenario: Deploying a validation
- **WHEN** a Job made from the template runs with target `validation`, action `deploy` and a valid package
- **THEN** the validation of that package is deployed as `make flink-deploy` deployed it before this change, including the Fuseki graphs, the Kafka Connect restart and the deploy check, and the Job succeeds

#### Scenario: Undeploying a validation
- **WHEN** a Job runs with target `validation` and action `undeploy`
- **THEN** the validation is undeployed as `make flink-undeploy` undeployed it before this change, and the Job succeeds

#### Scenario: Invalid parameters
- **WHEN** a Job runs with an unknown target, an action its target does not take (the model with `deploy` or `undeploy`, the validation with `import`), a package together with `undeploy`, or `deploy` or `import` without a package
- **THEN** it exits with code 2, its result has outcome `invalid` and names the parameter, and nothing in the cluster has changed

#### Scenario: Importing a model
- **WHEN** a Job made from the template runs with target `model`, action `import` and a valid package
- **THEN** the package's main model is in the broker as `kms-deployer/model-import` defines, and the Job succeeds

### Requirement: The package is an archive verified before use
The package SHALL be handed over as a `.kms.zip` archive of `contracts/kms-package`. The Job SHALL verify it as that contract requires before using any of it, SHALL report its name, version and package digest, and SHALL refuse a package whose format it does not implement.

#### Scenario: A tampered archive
- **WHEN** the Job is given an archive in which one member was changed after packing
- **THEN** it exits with code 3, its result has outcome `rejected` and names the member, and nothing in the cluster has changed

#### Scenario: A valid archive
- **WHEN** the Job is given a valid archive
- **THEN** its result names the package's name, version and package digest

### Requirement: The package from an authenticated in-cluster URL
With the source `url`, the Job SHALL fetch the archive only from a service in the cluster, given by a service name or a name ending in `.svc` or `.svc.cluster.local`. It SHALL follow no redirect, SHALL require the expected package digest as a parameter, and SHALL reject an archive with another digest. It SHALL send its own ServiceAccount token, issued for the audience `kms-deployer-package` and valid for at most 600 s, as a bearer token.

#### Scenario: A URL outside the cluster
- **WHEN** the Job runs with a `PACKAGE_URL` whose host is a public name or an IP address
- **THEN** it exits with code 2 before any connection is made, and its result names the URL as not in the cluster

#### Scenario: Another digest
- **WHEN** the archive served at the URL has a package digest other than `PACKAGE_DIGEST`
- **THEN** the Job exits with code 3, its result says the digests differ, and nothing in the cluster has changed

#### Scenario: The token the server sees
- **WHEN** the Job fetches the archive from a test server in the cluster
- **THEN** the request carries a bearer token that a TokenReview with audience `kms-deployer-package` accepts as the ServiceAccount `kms-deployer` of the platform's namespace, and that expires at most 600 s after it was issued

#### Scenario: A redirect
- **WHEN** the server answers the fetch with a redirect
- **THEN** the Job does not follow it, exits with code 3, and nothing in the cluster has changed

### Requirement: The package copied into the Job
With the source `copy`, the Job SHALL wait for the archive and a completion marker in its package directory for a time limit, and SHALL exit with code 3 if they do not arrive in time.

#### Scenario: Copied in
- **WHEN** a caller copies an archive and then the marker into the waiting Job's pod
- **THEN** the Job proceeds with that archive

#### Scenario: Nothing copied
- **WHEN** no marker arrives within the time limit
- **THEN** the Job exits with code 3 and its result says that no package arrived

### Requirement: The result in the termination message
The Job SHALL write its result as one JSON object to its container's termination message. It SHALL hold the contract version, the target, the action, the dry run flag, the outcome, the package's name, version and digest, who asked for the run, the failed step if any, a message, the counts of the target, and for `busy` the Lease holder. It SHALL hold no list of entities, keys or triples. The complete result SHALL also be the last line of the log, after `kms-deployer result: `.

#### Scenario: Read from the pod
- **WHEN** a Job has ended with any exit code other than a kill of its container
- **THEN** the pod's container status holds a termination message that parses as JSON and has the fields of the contract, and its outcome matches the exit code

### Requirement: The result fits in 4096 bytes
The result in the termination message SHALL be at most 4096 bytes in UTF-8. If it would be longer, the Job SHALL shorten the message first, then the package's name and version, and then who asked, until it fits, and SHALL set `truncated` to true, while the log line keeps the complete result.

#### Scenario: A long message
- **WHEN** a step fails with an error text of 10000 bytes
- **THEN** the termination message is at most 4096 bytes, parses as JSON, has `truncated` true, and the last log line holds the complete error text

#### Scenario: A dry run of a large model
- **WHEN** a dry run of the model target concerns 50000 entities
- **THEN** the termination message holds only the counts, and the log lists the entity ids per class

### Requirement: Exit codes
The Job SHALL exit with 0 for `succeeded`, 1 for `failed`, 2 for `invalid`, 3 for `rejected`, 4 for `busy` and 5 for `precondition`. For every code other than 0 and 1, nothing in the cluster SHALL have changed. The Job SHALL NOT be retried by Kubernetes.

#### Scenario: A failed step
- **WHEN** a step of the deploy fails
- **THEN** the Job exits with code 1, its result names the step, and the Job has no second pod

#### Scenario: Nothing to import
- **WHEN** a Job imports a package that has no main model
- **THEN** it exits with code 5, outcome `precondition`, and nothing has changed

### Requirement: Steps in the log
The Job SHALL log the start and the end of each of its steps, with the step's name, its outcome and a UTC timestamp, in a form a caller can follow while the Job runs.

#### Scenario: Following a deploy
- **WHEN** a caller follows the log of a running validation deploy
- **THEN** it sees, in order, the start and end of fetching, verifying, building and deploying the package, each with a timestamp, before the result line

### Requirement: One deploy per target at a time
A Job SHALL hold its target's Lease from before it fetches the package until it ends, renewing it while it runs. A Job that finds the Lease held by another Job whose pod runs and whose Lease has not expired SHALL change nothing and exit with code 4, naming the holder and since when it holds the Lease. The two targets SHALL have separate Leases.

#### Scenario: A second caller
- **WHEN** a validation deploy runs and a second validation deploy Job starts
- **THEN** the second Job exits with code 4 within its first minute, its result names the first Job as holder, and the first deploy completes unaffected

#### Scenario: Different targets
- **WHEN** a model import starts while a validation deploy runs
- **THEN** both run and complete

### Requirement: A stale Lease is taken over
A Job SHALL take over a Lease whose holder's pod is gone or not running, or whose renewal has expired, and SHALL report whom it took over from. Two Jobs taking over the same Lease at once SHALL result in exactly one holder.

#### Scenario: The holder died
- **WHEN** a validation deploy's pod is deleted mid-deploy and a new validation deploy Job starts
- **THEN** the new Job takes over the Lease without waiting for its expiry, reports the dead Job as the one it took over from, and completes the deploy; the validation is then that of the new Job's package

#### Scenario: Two at once
- **WHEN** two Jobs start at the same moment while the Lease is free or stale
- **THEN** exactly one of them deploys and the other exits with code 4

### Requirement: Least-privilege rights of the Job
The Job SHALL run as the ServiceAccount `kms-deployer`, whose rights SHALL be namespaced to the platform's namespace and limited to what the deploy needs. It SHALL NOT have rights on cluster-scoped resources, on other namespaces, to port-forward, or to exec into pods other than the Postgres and Kafka broker pods of the platform.

#### Scenario: What the deployer may not do
- **WHEN** the rights of the ServiceAccount `kms-deployer` are checked
- **THEN** it may not list namespaces, create ClusterRoles, read Secrets of another namespace, port-forward, or exec into the Scorpio pod

### Requirement: The rights of a caller
The platform SHALL provide a Role for callers that allows creating, reading, watching and deleting Jobs, reading their pods and logs, reading the Job template, what is deployed and the prepared builds' ConfigMap `kms-deployer-prepared`, and reading the Leases, and nothing else; it SHALL NOT write any ConfigMap.

#### Scenario: What a caller may read
- **WHEN** the rights of a ServiceAccount bound to the caller Role are checked
- **THEN** it may get `kms-deployer-job`, `shacl-validation-fingerprint` and `kms-deployer-prepared`, and may not update or delete any of them, nor read Secrets

### Requirement: A Job of the deployer runs only as its template defines
A Job or Pod that runs as `kms-deployer` SHALL be admitted only with the template's image, command and volumes, without host paths, privileges or further containers. A Job created by a caller SHALL be admitted only if it runs as `kms-deployer`.

#### Scenario: Another image
- **WHEN** a caller creates a Job that runs as `kms-deployer` with another image
- **THEN** the cluster refuses the Job

#### Scenario: Another ServiceAccount
- **WHEN** a caller creates a Job that runs as another ServiceAccount of the namespace
- **THEN** the cluster refuses the Job

#### Scenario: A Job from the template
- **WHEN** a caller creates a Job from the template with its own parameters and name
- **THEN** the cluster admits it

### Requirement: What is deployed is readable
A caller SHALL be able to read, without starting a Job, which package the validation holds: its name, version and package digest, in the ConfigMap `shacl-validation-fingerprint`. The model import keeps no such state.

#### Scenario: After a deploy
- **WHEN** a package was deployed as validation
- **THEN** the ConfigMap `shacl-validation-fingerprint` names the package with its digest

### Requirement: Who asked
A caller SHALL say who asked for a run in the container's environment variable `REQUESTED_BY`, and in no other way. The Job SHALL log it at its start and SHALL report it in its result. `make` SHALL pass the caller's `REQUESTED_BY`, or `make@<host>` when it is unset.

#### Scenario: A GUI's user
- **WHEN** a caller starts a Job with `REQUESTED_BY` set to a user's name
- **THEN** the Job's log names that user at its start, and its result's `requestedBy` is that name

### Requirement: make deploys through the Job
`make flink-deploy` and `make flink-undeploy` SHALL run the Job, with the package or the separate SHACL, knowledge and model files they deploy, and with the build settings they honour. They SHALL show the Job's log and SHALL exit with the Job's exit code.

#### Scenario: make flink-deploy
- **WHEN** `make flink-deploy KMS=<package>` runs
- **THEN** a Job of the deployer ran the validation deploy of that package, its log was shown, and make exits with the Job's exit code

#### Scenario: The e2e files
- **WHEN** an e2e target runs `make flink-deploy` with separate SHACL, knowledge and model files
- **THEN** the Job deploys exactly those files

#### Scenario: A model import with make
- **WHEN** `kms_deployer_run.sh model import <package>` runs
- **THEN** a Job of the deployer imported that package's main model, with the package copied in as for a validation deploy

#### Scenario: Without the chart
- **WHEN** `make flink-deploy` runs on a cluster without the deployer's Job template
- **THEN** it exits with a non-zero status and says that the kms-deployer chart must be installed, and nothing has changed

### Requirement: The same content, the same digest
The archive that `make` packs for the Job SHALL depend only on the package's content: the same members with the same bytes SHALL give the same archive bytes and the same package digest, whatever the files' times, modes, owners or order on disk. When the package directory holds a `SHA256SUMS` that its members no longer match (a released package unpacked and changed since), packing SHALL say so, naming the package's name and version, both digests and the members that differ, and SHALL go on.

#### Scenario: Packed twice
- **WHEN** the same package content is packed twice, from two directories whose files have other times and modes
- **THEN** both archives are byte-identical and have the same package digest

#### Scenario: Changed since it was packed
- **WHEN** a package directory unpacked from version 0.1.1 has a changed `shacl.ttl` and is packed
- **THEN** packing warns that the package 0.1.1 was packed with the digest of its `SHA256SUMS` and now has another, names `shacl.ttl`, and the archive has the new digest

### Requirement: A dry run of what is deployed answers at once
A dry run of a validation deploy SHALL answer `unchanged` without a build when the package's digest is the deployed package's, the build key is the one kept with it, and the kept job runs with all its tasks. The build key SHALL name the image's build inputs and the settings that change the build. A deploy SHALL keep its build key beside the fingerprint. The result's validation SHALL say whether it came from this cache. Anything else, and every real deploy, SHALL build as without it.

#### Scenario: A dry run of what is deployed
- **WHEN** a dry run deploys the package that is deployed, with an image of the same build inputs and the same build settings, and its job runs with all its tasks
- **THEN** the result says `unchanged` with `cached: true`, and nothing was built, rendered or changed

#### Scenario: Another image or setting
- **WHEN** a dry run deploys the deployed package with an image built from other inputs, or another `SPARQL_ENGINE`
- **THEN** it builds, and the result says `cached: false`

#### Scenario: A real deploy
- **WHEN** the deployed package is deployed again for real
- **THEN** it builds and re-applies as before, and keeps its build key

### Requirement: The Job's resources
The Job SHALL request one CPU and may use two by default, with the memory as before; an environment of the platform MAY set other resources.

#### Scenario: A busy node
- **WHEN** the chart is installed without other resources
- **THEN** the Job template requests one CPU, limits it to two, requests 512Mi and limits 2Gi

### Requirement: A deploy says when the validation runs
A real validation deploy SHALL log `<UTC time> kms-deployer progress: {json}` with `phase: "catching-up"`, `validation: "running"`, the Flink job id and the step numbers once the validation's job runs the package, before the re-snapshot; then the phases `snapshots-done`, `consumers-quiet` and `alerts-posted` alike. Lease, result and exit code SHALL stay those of the whole deploy. A dry run SHALL log no progress line.

#### Scenario: A new package
- **WHEN** a new package replaces the validation
- **THEN** the progress line with `catching-up` and the new job's id follows the step that started the new job and precedes the re-snapshot, and the phases follow in their order

#### Scenario: An unchanged package
- **WHEN** the deployed package is deployed again for real
- **THEN** the `catching-up` line names the running job and follows the reset of Core Services

#### Scenario: A dry run
- **WHEN** a dry run deploys a package
- **THEN** its log has no progress line

#### Scenario: A failure while it catches up
- **WHEN** the re-snapshot fails after the `catching-up` line
- **THEN** the deploy fails, and the Lease was held until then

### Requirement: The resync's steps say when they ran
Every step of the resync SHALL end with the time it began and ended, and the steps that reset Core Services and install a package SHALL say when their parts ended.

#### Scenario: A new package
- **WHEN** the resync installs a new package
- **THEN** each step's `took` line names its start and end, and the restart of Core Services, its new job, the install and the removal of knowledge each have a time

### Requirement: A package is prepared when it is verified
A Job with `TARGET=package ACTION=verify` SHALL check the package without a Lease and refuse `DRY_RUN=true`. With `PREPARED_URL`, a package that verifies SHALL be built once, stored at `PREPARED_URL` with the Job's projected token and its build key, and recorded with its SHA-256 and size in the ConfigMap `kms-deployer-prepared`, which only the deployer writes. The result SHALL carry `prepared`, `prepareMessage` and `build`. A build that fails SHALL NOT reject the package.

#### Scenario: A package is uploaded
- **WHEN** a valid package is verified with a `PREPARED_URL`
- **THEN** the build is stored and recorded under the package digest, and the result says `prepared: true` with the build key

#### Scenario: A rejected package
- **WHEN** a package that does not verify is verified
- **THEN** the Job exits 3, and nothing is built, stored or recorded

#### Scenario: The build fails
- **WHEN** the build or the upload of a valid package fails
- **THEN** the Job exits 0, the result says `prepared: false` and why, and nothing is recorded

### Requirement: A deploy uses only its own prepared build
A validation deploy or dry run with `PREPARED_URL` SHALL use a stored build only when the deployer's record for its `PACKAGE_DIGEST` names the Job's build key, and the download carries that key and has the recorded size and SHA-256; then it SHALL neither fetch, check, assemble nor build. Otherwise it SHALL say why and build as without it. `make flink-deploy` SHALL build as before.

#### Scenario: A prepared package is deployed
- **WHEN** a package prepared by this image with these build settings is deployed
- **THEN** the deploy reads the stored build, the package is not fetched, and the result says `prepared: true`

#### Scenario: Anything does not match
- **WHEN** the stored build was changed, is missing, is not recorded, or was built by another image or with other settings
- **THEN** the log says that the prepared build is not usable and why, and the deploy builds as before

### Requirement: The current build key can be read
The ConfigMap `kms-deployer-prepared` SHALL hold the current build key under `build`: a hook Job SHALL record it after every install or upgrade of the deployer's chart, every Job of the deployer SHALL record its own at its start, and `make kms-deployer-build-key` SHALL run a Job that only records it, for an image updated without the chart. The chart's documentation SHALL say that such an update needs it. A caller SHALL be able to read the ConfigMap and not to write it.

#### Scenario: The image changes
- **WHEN** the deployer's chart is upgraded, or a Job runs on an image of other build inputs
- **THEN** `build` names the new key, and a caller sees that the packages prepared before are outdated

#### Scenario: An image updated without the chart
- **GIVEN** the deployer's image was pushed again under the same tag, from other build inputs, and the chart was not upgraded
- **WHEN** `make kms-deployer-build-key` runs
- **THEN** a Job of the new image records its key under `build`, exits 0 with outcome `succeeded` and the key in its result, takes no Lease and changes nothing else

#### Scenario: A stale key
- **GIVEN** `build` still names the key of an earlier image
- **WHEN** a package prepared under that key is deployed by a Job of the new image
- **THEN** the deploy does not use the prepared build, says why, and builds as without it

### Requirement: A prepared package says what its deploy would do
The entry of a prepared package in `kms-deployer-prepared` SHALL hold `fingerprint`, the validation fingerprint its deploy computes; a build without one SHALL NOT be prepared. With the entry's `build` the current key, a caller SHALL read a deploy as unchanged when this equals the kept fingerprint, and as a replace otherwise, without a Job. The deploy SHALL still decide on its own.

#### Scenario: The deployed package again
- **WHEN** the deployed package is prepared again with the current build key
- **THEN** its entry's `fingerprint` equals the kept one, and its deploy, while the job runs, answers `unchanged`

#### Scenario: Another package
- **WHEN** a package with other shapes, knowledge or tables is prepared
- **THEN** its entry's `fingerprint` differs from the kept one, and its deploy replaces the validation
