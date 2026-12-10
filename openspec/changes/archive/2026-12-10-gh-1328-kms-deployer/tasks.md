# Tasks

## 1. Model target (semantic-model/kms-deployer, Python)

- [x] 1.1 Write unit tests first for:
  - reading only the package's own model-instance role (format 1, and format 2 with a component that has a model);
  - merging documents with one id;
  - the most recent instance per attribute and dataset by the platform's rule (three timestamps, two datasets, without `observedAt` counting as now, a tie rejected);
  - every entity naming the package's published context.

  Verify: the tests fail without the implementation.
- [x] 1.2 Implement the model reader; verify: the tests of 1.1 pass.
- [x] 1.3 Write unit tests first, against a fake broker, for the import: "Attributes devices write", "Imported twice", "A smaller package", "Before an import", "No main model", "No deployment state", and the model with `deploy`/`undeploy` and the validation with `import` refused (exit 2).
- [x] 1.4 Implement the broker client (Keycloak client credentials, the entity read, batch upsert `options=update`) and the import. Verify: 1.3 passes; coverage of the module is above 80 %.

## 2. Entrypoint and contract (semantic-model/kms-deployer)

- [x] 2.1 Write unit and bats tests first for:
  - parameter validation (exit 2);
  - the in-cluster URL check (public host, IP, `.svc`, bare service), no redirects, digest mismatch, the bearer token (exit 3);
  - copy-in with and without the marker, and its timeout;
  - archive verification (tampered member → exit 3, naming it);
  - the result writer (≤4096 bytes, truncation with `truncated`, last log line complete, outcome ↔ exit code);
  - the step log lines and `REQUESTED_BY`.

  Verify: the tests fail first.
- [x] 2.2 Write unit tests first for the Lease against a fake API: take, renew, release, busy (exit 4 with holder and since), takeover on expiry and on a missing or non-running holder pod, a conditional update race with exactly one winner, separate Leases per target.
- [x] 2.3 Implement the entrypoint (parameters, Lease with a renew loop, fetch or copy, verify, assemble, dispatch to the targets, result, exit codes). Verify: 2.1 and 2.2 pass; coverage above 80 %.
- [x] 2.4 Write the Dockerfile and build it with docker compose (shacl2flink, the SDK, the helm files, helm, helmfile, kubectl, jq, yq, curl, bats, the Kafka clients of the broker's version, a JRE, `BUILD_ID`, `HELM_PLUGINS` where the image keeps the plugins). Verify: the image starts its entrypoint (the Job's parameters come from its environment: run without them it answers `invalid`, naming `TARGET`), it holds the hash of its build inputs in `/opt/kms-deployer/BUILD_ID`, and bats tests (`kms-deployer-image.bats`) check that the Kafka client version equals the one in `helm/charts/kafka` and where `BUILD_ID` is written. Verified on a local build of the image and by the cluster suites, which run the image built in CI.

## 3. shacl2flink

- [x] 3.1 Write bats tests first for `kafka_tool`/`kafka_feed`/delete-records in `direct`, `exec` and `auto` modes, with stubbed `kubectl` and Kafka scripts: `auto` picks `direct` when the clients and the bootstrap service answer, else `exec`, and says which. Verify: they fail first.
- [x] 3.2 Implement `KAFKA_MODE` in `shacl_resync.sh`; verify: 3.1 passes, and so do the existing resync unit and bats tests.
- [x] 3.3 In-cluster service addresses instead of port-forwards in `validation_job.sh` and `fuseki_kms.sh` when `KUBERNETES_SERVICE_HOST` is set, with bats tests using stubs. Verify: the tests pass, and the host-side path is unchanged.
- [x] 3.4 Package identity in `shacl-validation-fingerprint` (`deploy_validation.sh`), written only with the fingerprint. Verify with bats tests using stubs: "After a completed deploy", "After a failed deploy".
- [x] 3.5 Makefile:
  - move today's recipes to `validation-deploy` and `validation-undeploy`;
  - make `flink-deploy` and `flink-undeploy` run `kms_deployer_run.sh` (pack, or an ad-hoc package from `SHACL`/`KNOWLEDGE`/`MODEL`; the template; copy-in; the log; the exit code; the allowlisted build settings; `REQUESTED_BY`).

  Verify with bats tests of the wrapper with a stubbed kubectl, including "Without the chart" and "A model import with make".
- [x] 3.6 A reproducible build: the blank nodes the compiler mints are labelled after their origin. Write the test first: the same package compiled in three processes with different hash seeds gives the same files. Verify: it fails first, then passes, as do the unit and SQLite tests.
- [x] 3.7 Reproducible packing and the warning for a changed release: tests that the same content (other times, modes and order; the loose e2e files too) packs to the same bytes, and that packing an edited directory names both digests and the members that differ.
- [x] 3.8 A build reads the package through the SDK: `semforge assemble` takes a plain package; the Makefile always builds from the assembled form, never replaces `KMS` by it (a nested make after `clean` still finds it), fails a refused package with the SDK's reason, needs no package for the goals that read none, and a dry run skips `test-flink-is-deployed`. Tests first: SDK unit tests (root, grouped, model and role directories, entities unchanged, the command) and `tests/layouts/test.sh` (`make test-layouts` in the Build workflow: root, grouped build, refused package, no SDK for `make clean`, the `validation-deploy` dry-run chain on a grouped package with the cluster and helmfile stubbed). Verify: they fail first; the default package builds byte-identical output through the SDK and from its files.

## 4. Fast deploys

- [x] 4.1 The dry-run cache (design 14): tests first in test_main.py (cache hit, unknown or failed check builds, a real deploy records the key) and deploy-validation.bats (`KNOWN_ONLY` hit, another package, another key, a job without all its tasks, without a key or package, only for a dry run). Implement the build key and `KNOWN_ONLY`. Verify: the tests pass.
- [x] 4.2 The prepared build (design 15): tests first in test_prepared.py, test_kube.py, test_main.py, layouts case 7 and kms-deployer-chart.bats for "A package is uploaded", "A rejected package", "The build fails", "A prepared package is deployed", "Anything does not match", the fingerprint of the entry (`FINGERPRINT_ONLY`), and the hook Job. Implement `TARGET=package` (`verify`, `build-key`), `make validation-prepare`, `prepared.sh`, the ConfigMap `kms-deployer-prepared` and the caller's read right. Verify: the tests pass.
- [x] 4.3 The build key after an image-only update: tests first for `kms_deployer_run.sh package build-key` (bats, stubbed kubectl: a Job with `TARGET=package ACTION=build-key`, no copy-in, the exit code) and the `make kms-deployer-build-key` target; "A stale key" in test_main.py. Implement them and a README for `helm/charts/kms-deployer` that names the values, the callers, the hook, and that an image updated without the chart needs `make kms-deployer-build-key`. Verify: the tests pass.
- [x] 4.4 The Job's resources: tests first in kms-deployer-chart.bats ("A busy node", `kmsDeployer.resources` from the helmfile environment). Implement. Verify: the tests pass.
- [x] 4.5 Progress and step times (design 17): tests first in shacl-resync.bats (`catching-up` after the new job, the phases in order, no line in a dry run, a failure after `catching-up`, `took` with start and end) and test_main.py (`KMS_DEPLOYER_PROGRESS` only for a real deploy). Implement. Verify: the tests pass.
- [x] 4.6 The resync's replace (design 15–17, 19): tests first in shacl-resync.bats and deploy-validation.bats for "A new package" and "The tables fail" (tables while Core Services restarts), "A package removes knowledge" (tombstones after the new job, before the re-snapshot), "A replace", "A key re-sent after the emptying", "No replace by a package" (`iff.rdf`), and the stop step's one call per Kafka tool (a topic without partitions, a failed deletion, records left). Implement. Verify: the tests pass, and so do the existing resync tests.

## 5. SemForge SDK

- [x] 5.1 Strict Turtle (design 18): tests first in `tests/unit/test_conformance_turtle.py` for "An invalid IRI", "A literal as subject", a malformed number and valid Turtle, and that the repository's packages keep their verdict. Implement the check with `pyoxigraph`, add it to the SDK's requirements. Verify: the tests fail first, then pass; the SDK unit suite passes in CI.

## 6. Helm and CI

- [x] 6.1 Chart `helm/charts/kms-deployer`:
  - the ServiceAccount, Role and RoleBinding of the deployer;
  - the caller Role and its bindings from `kmsDeployer.callers` (from the helmfile environment; default none);
  - the `kms-deployer-job` template ConfigMap (projected token, `emptyDir`, resources, defaults);
  - the ValidatingAdmissionPolicy and its binding;
  - the build-key hook Job.

  Add the release to the platform's helmfile. Verify: `helm template`, `helm lint` and kms-deployer-chart.bats pass, including "What a caller may read" (the caller Role gets the three ConfigMaps, writes none).
- [x] 6.2 Keycloak: the client `kms-deployer` (service account, `Factory-Admin`) and the secret `keycloak-client-secret-kms-deployer`, also on an installed platform (post-upgrade hook). Verify: the Job writes the main model to Scorpio with that client's token (`test-kms-deployer-model`, on the freshly installed CI platform: the realm import); on a platform installed before this change, the post-upgrade hook created the client (a local platform upgrade); `kms-deployer-chart.bats` checks that the realm's factory-admin scope keeps its role.
- [x] 6.3 Image build in `docker-compose.yml`, `test/build-local-platform.sh` and `build.yaml`; path mapping in `.github/scripts/e2e-shards.sh` (`semantic-model/kms-deployer/**` and `helm/charts/kms-deployer/**` → the shards that deploy a validation). Verify: the shard selector's tests.

## 7. Cluster tests (end to end)

- [x] 7.1 A bats suite `test-kms-deployer`, run in the `flink-deploy` K8s shard, through the real chart, admission policy and image:
  - the chart's objects, and "What the deployer may not do" (`kubectl auth can-i --as`: port-forward, namespaces, ClusterRoles, another namespace's Secrets);
  - "Another image", a host path, a second container, and "A Job from the template" (server-side dry runs);
  - "make flink-deploy", "After a deploy" (the fingerprint names the package), "Read from the pod" (the termination message, at most 4096 bytes, equal to the log's last result);
  - a dry run of the deployed package (unchanged, nothing changed);
  - "A second caller" (busy, naming the holder) and a stale Lease of a gone pod taken over;
  - a package that does not verify refused before any Job;
  - "An image updated without the chart" (`make kms-deployer-build-key` records the key, no Lease);
  - "make flink-undeploy".

  The scenarios a cluster cannot provoke on demand ("Two at once", "The holder died" mid-deploy, "The token the server sees", "A URL outside the cluster", "A redirect", "A long message", "Different targets") are unit tests of 2.1 and 2.2 against fakes.
- [x] 7.2 A bats suite `test-kms-deployer-model`, in the same shard, against the real Scorpio with a device entity written before the import: "Before an import" (the dry-run counts), "Attributes devices write" and the latest instance, "Imported twice" with no deployment state, and the model refusing `deploy` and `undeploy`. "Requests of the deployer" is a unit test of the broker client (1.3).
- [x] 7.3 The existing e2e targets (`test-flink-e2e`, `test-flink-deploy-e2e`, the ladder and throughput shards) run through the Job. Two of their checks follow the Job: `test-flink-e2e` also builds the e2e package on the runner, for the counts the shared-joins and ladder suites compare the job with (the Job builds in its pod; a build is reproducible), and `test-shacl-flink-deploy` takes the dropped knowledge triple as gone when it is absent from `iff.rdf` (a package replace empties it) or a tombstone. Verify: the K8s e2e shards pass on the PR head. Verified: broker, device, flink, flink-deploy and flink-throughput pass; the ladder shard is selected only for the ladder's own files, which this change does not touch.
- [x] 7.4 "A large knowledge switch": the broker's limit at 800Mi, a large OPC UA package deployed, then a package whose knowledge removes more than 200000 keys. Verify on a local platform (a broker of that size is not a CI shard): no broker restart (`restartCount` unchanged) and exact knowledge afterwards; in CI, bats tests of 3.1 check that the Job's resync runs the clients outside the broker. Measured on a local platform before this PR: the switch completed, the broker's `restartCount` stayed unchanged, the knowledge was exactly the new package's.
- [x] 7.5 Coverage above 80 % for the changed Python and the new shell, stated in the PR. Measured: `semantic-model/kms-deployer` 93.0 % (pytest-cov, 162 tests); the added lines of the changed shell scripts 92.8 % (bash xtrace over `test/bats-unit` and `make test-layouts`).
