# Proposal

Issue: #1328

## Why

Today a KMS package is deployed only with `make flink-deploy`. It must run from
a checkout on a machine with cluster access, `make setup` done, and helm,
helmfile, kubectl, yq and the shacl2flink Python stack installed. A GUI
(XANA-AI-PDT) is to deploy, replace and undeploy the validation of uploaded
packages, and import their models. It cannot
run make, and it must not get a second deploy implementation that drifts from
the first.

Two further gaps:

- **The NGSI-LD model of a package reaches Scorpio by no deploy path.**
  shacl2flink reads it only for its SQLite tests. A data explorer needs to
  import the package's main model into the broker, without deploying a
  validation and without touching what devices and other tools wrote.
- **#1325.** The resync writes the tombstones of removed knowledge, and its
  marker alert, with console clients that it runs via `kubectl exec` inside
  the Kafka broker container. Their memory counts against the broker's limit.
  A package switch with ~219k tombstones OOM-killed the broker at its chart
  limit of 800Mi.

## What Changes

- **A KMS deployer image** (`kms-deployer`), built and tagged with the other
  platform images. It holds shacl2flink, the SemForge SDK for packages with
  components, the SHACL release's helm files, helm, helmfile, kubectl, the
  Kafka command-line clients and the deploy check.
- **A Kubernetes Job is the one deploy path.** The Job runs that image with:
  - a **target** and its **action**: `validation` with `deploy` (which
    replaces the deployed validation, what `make flink-deploy` does today) or
    `undeploy`; `model` with `import`, the NGSI-LD data of the package's main
    model into Scorpio;
  - an optional **dry run**.
- **The package goes in as a `.kms.zip` archive** (`contracts/kms-package`),
  verified with its digest before anything is used. It comes either:
  - from an in-cluster URL, fetched with the Job's own short-lived
    ServiceAccount token; or
  - by copy into the waiting Job pod, which is what make uses.
- **A documented Job contract for programmatic callers.**
  - A Job template published by the chart.
  - Parameters as environment variables.
  - A machine-readable result of at most 4096 bytes in the pod's termination
    message.
  - Step-marked logs and defined exit codes.
  - A Lease per target, so that only one run per target is active at a
    time, taken over when its holder is dead or expired.
  - Who asked, in the environment variable `REQUESTED_BY`, logged and in the
    result.
  - A least-privilege ServiceAccount for the Job, a caller Role for a GUI
    backend, and an admission policy. The policy lets the deployer's
    ServiceAccount run only the deployer's image and command.
- **The model import**:
  - It imports only the package's own model-instance role, without its
    components' models.
  - It keeps the most recent instance per entity, attribute and datasetId.
  - It upserts into Scorpio (`options=update`) with a dedicated Keycloak
    client: idempotent, it deletes nothing and keeps no deployment state.
  - The dry run reports the numbers to create and update, for a confirmation
    dialog.
- **The resync's Kafka clients run in the Job's pod against the bootstrap
  service.** The `kubectl exec` path into the broker stays only as a fallback
  for a host-side run that cannot reach the bootstrap service. This fixes
  #1325.
- **`make flink-deploy` and `make flink-undeploy` run the Job**:
  - they pack what they deploy today into an archive;
  - they start the Job and copy the archive in;
  - they follow the Job's log;
  - they exit with its exit code.

  The K8s e2e shards that deploy a validation therefore test the Job.
- **What is deployed can be read.** The fingerprint ConfigMap of the
  validation also names the package (name, version, digest), so a caller can
  show it without starting a Job.
- **Packing is reproducible and says when a release was edited.** The same
  package content gives the same archive and digest, tested; packing a
  directory whose `SHA256SUMS` no longer matches its members warns, naming
  both digests and the members that differ.
- **A build is reproducible.** The blank nodes the compiler mints are labelled
  after their origin, so the same package gives the same fingerprint in every
  build, and a redeploy of an unchanged package is not a replace.
- **shacl2flink reads a package only through the SDK.** Every package is
  built from the form `semforge assemble` gives it, so a package with its model
  grouped under `model/` builds, and the Makefile keeps no copy of the
  package rules.
- **A deploy is fast where it can be.**
  - A dry run of the deployed package with the same image and settings answers
    `unchanged` from a build key kept beside the fingerprint, without a build.
  - `TARGET=package ACTION=verify` builds a package once, when it is uploaded,
    stores the build at `PREPARED_URL` and records it in the ConfigMap
    `kms-deployer-prepared`, with the fingerprint its deploy would compute; a
    deploy with a matching record uses it. The current build key is recorded
    by a chart hook, by every Job, and by `make kms-deployer-build-key` for an
    image updated without the chart.
  - The Job requests one CPU and may use two.
  - A replace writes the new tables while Core Services restarts, empties
    `iff.rdf` once the old job stopped, drops the removed knowledge while the
    new job catches up, and empties the stop step's topics with one call per
    Kafka tool.
  - A real deploy logs `kms-deployer progress:` lines once the validation
    runs, and every resync step says when it began and ended.
- **The package check parses Turtle strictly**, with Oxigraph: much faster, and
  it refuses invalid IRIs and terms that the check only warned about before.

## Capabilities

### New Capabilities
- `contracts/kms-deployer`: the Job interface between the platform and its
  callers (make, CI, a GUI backend):
  - how the package is handed over;
  - parameters, result, logs and exit codes;
  - one deploy per target at a time;
  - the ServiceAccounts, roles and admission policy;
  - the validation target as the one path of `make flink-deploy`.
- `kms-deployer/model-import`: what the model import writes into the context
  broker, as an idempotent upsert without deployment state, and its dry run.

### Modified Capabilities
- `contracts/kms-package`: Turtle is parsed strictly.
- `shacl2flink/alert-resync`: the resync's Kafka clients run outside the
  broker; a replace writes the tables while Core Services restarts, empties
  `iff.rdf` and drops the removed knowledge while the new job catches up.
- `shacl2flink/validation-deployment`: the kept fingerprint names the
  deployed package; a build is reproducible and reads the package through the
  SDK.

## Impact

- **New component `semantic-model/kms-deployer`:**
  - Dockerfile and entrypoint;
  - the model target (Python);
  - unit and bats tests.
- **New chart `helm/charts/kms-deployer`:**
  - ServiceAccounts, Roles, RoleBindings, the Job template ConfigMap and the
    ValidatingAdmissionPolicy;
  - a release in the platform's helmfile;
  - the Keycloak client `kms-deployer`, with its secret, in the Keycloak
    chart.
- **`semantic-model/shacl2flink`:**
  - `shacl_resync.sh` (`kafka_tool`, `kafka_feed` and delete-records in direct
    mode);
  - `validation_job.sh`, `fuseki_kms.sh` (service addresses in the cluster
    instead of port-forwards);
  - the Makefile (`flink-deploy`/`flink-undeploy` run the Job; the current
    recipes move to targets the image runs);
  - `deploy_validation.sh` (package identity in the fingerprint ConfigMap).
- **Build and CI:**
  - `docker-compose.yml`, `test/build-local-platform.sh` and `build.yaml`
    (the image);
  - the K8s e2e shards that deploy a validation (`flink`, `flink-deploy`,
    `flink-ladder`, `flink-throughput`) now deploy through the Job;
  - `.github/scripts/e2e-shards.sh` maps the new paths.
- **Contracts between components:**
  - A new contract, `contracts/kms-deployer`, between the platform and its
    callers. XANA-AI-PDT is its first external consumer.
  - `contracts/context-broker` does not change. The model import uses the
    entity read and the batch upsert it already names, and a token with
    `Factory-Admin`.
  - `contracts/kms-package` gains one requirement: Turtle is parsed strictly.
    The deployer is a consumer of the archive form.
- **SemForge SDK:** `semforge assemble` takes a plain package too; the package
  check parses Turtle with `pyoxigraph` (a new dependency of the SDK, the
  version shacl2flink pins).

## Out of Scope

- The XANA-AI-PDT side: upload, the kms-admin role, the dialogs and the
  serving of the uploaded archive. This change only fixes the contract that
  XANA consumes.
- Removing an imported model, or entities and attributes that a later import
  no longer names. The import only upserts; deletion stays with the broker's
  own tools.
- The models of a package's components, and SHACL or knowledge in Fuseki for
  the model target.
- `make shacl-resync` (`REPLACE=none|fresh`) as a Job. It stays a host-side
  command; only its Kafka access gains the direct mode.
- Restore from a checkpoint (#1042).
- A package registry or upload service in the platform.
