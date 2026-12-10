# Design

## Context

`make flink-deploy` (semantic-model/shacl2flink) is the only deploy path. It builds the
SHACL release with `make helm` and runs `deploy_validation.sh`. That script compares a
fingerprint, then either applies the unchanged release or replaces the validation
through `shacl_resync.sh REPLACE=package`, whose install is `make deploy-install`. It
then uploads SHACL and knowledge to Fuseki, keeps the fingerprint and runs the bats
deploy check.

Everything the script reaches, it reaches through the Kubernetes API:

- `kubectl exec` into Postgres and into the Kafka broker;
- port-forwards to Alerta, Flink REST and Fuseki;
- helmfile, plus patches of BeamSqlStatementSet, FlinkSessionJob, KafkaTopic, the
  entity operator Deployment and ConfigMaps.

So it can run unchanged in a pod with a ServiceAccount. Nothing loads a package's
NGSI-LD model into Scorpio. `contracts/kms-package` defines a `.kms.zip` archive
with an integrity check and a package digest, and the SemForge SDK implements it
(`semforge verify`, `semforge pack`, `semforge assemble`).

The CI and local cluster run Kubernetes 1.33 (`rancher/k3s:v1.33.13-k3s2`), where
ValidatingAdmissionPolicy and projected ServiceAccount tokens with an audience are
generally available.

## Decisions

### 1. One image, one Job, the existing recipes inside

The image `kms-deployer` is built from the repository, like the other platform
images (`docker-compose.yml`, tag = `mainVersion`). It contains:

- the shacl2flink sources, with their Python requirements;
- the SemForge SDK;
- `helm/helmfile-shacl.yaml` with the files it reads (`common.yaml`, `environment/`,
  `values.yaml.gotmpl`, the adopt and keep-topics scripts);
- helm, helmfile, kubectl, jq, yq and curl;
- bats with the bats libraries, for the deploy check;
- the Apache Kafka command-line clients of the broker's version, with a headless JRE.

The entrypoint `kms-deployer` takes the parameters, takes the Lease, gets and
verifies the package, and then runs a target:

- **validation deploy:** today's `flink-deploy` recipe, renamed
  `validation-deploy` and run in the image with `KMS=<extracted package>`.
  `flink-deploy` itself becomes the host-side wrapper of decision 7.
- **validation undeploy:** today's `flink-undeploy` recipe, renamed
  `validation-undeploy`.
- **model import:** the Python module of decision 5.

A format-2 package is assembled in the image, as `assemble_kms.sh` does on a laptop.

Alternatives:

- *A long-running deployer service with an API.* It would be a new always-on
  component with its own auth, and more surface than a Job a caller starts and
  watches.
- *Reimplement the deploy in XANA.* That gives two paths that drift, which is
  exactly what the issue wants to end.
- *A Kubernetes operator with a `KmsDeployment` CR.* It is declarative and nice,
  but it is a new controller; the Job contract can be wrapped in one later.

### 2. How the package gets in

The input is always a `.kms.zip` archive. Before anything is used, it is verified as
`contracts/kms-package` requires: the integrity check, then the package check, with
the size limit of 512 MiB. The Job takes `PACKAGE_SOURCE`:

- **`url`**, for a programmatic caller.
  - `PACKAGE_URL` must name a service in the cluster: `http(s)://<service>.<namespace>.svc[.cluster.local][:port]/...`
    or `http(s)://<service>[:port]/...`. Any other host, an IP literal or a redirect
    is refused.
  - `PACKAGE_DIGEST` (`sha256:…`) is required. The download is rejected if the
    archive's package digest differs.
  - The Job sends `Authorization: Bearer <token>`. The token is the Job's own
    ServiceAccount token, projected with the audience `kms-deployer-package` and an
    expiry of 600 s.
  - The server (XANA) checks it with a TokenReview and expects the audience
    `kms-deployer-package` and the user
    `system:serviceaccount:<namespace>:kms-deployer`. It serves the archive only
    then, and, if it wants, only once per upload.
  - So the endpoint is not open: only a pod running as the deployer's
    ServiceAccount, within ten minutes of its start, can fetch. Even a leaked URL
    cannot swap content, because the digest is fixed by the caller.
- **`copy`**, for make and CI.
  - The container waits up to `COPY_TIMEOUT` (default 300 s) for
    `/package/incoming/package.kms.zip` and the marker
    `/package/incoming/.complete`, in an `emptyDir`.
  - The caller writes both with `kubectl cp`. This needs `pods/exec` on that pod,
    which a laptop or CI administrator has, and the caller Role of decision 6 does
    not give.

Alternatives:

- *ConfigMap or Secret.* Limited to 1 MiB, and large packages exceed it.
- *A PVC shared by the GUI and the Job.* Needs ReadWriteMany, or co-scheduling with
  the GUI's pod (the local-path storage of k3d is ReadWriteOnce). It also needs a
  lifecycle for old uploads, and a shared volume between two components.
- *SeaweedFS (S3) bucket.* The platform has SeaweedFS, but the deploy path would
  then depend on it, plus credentials for both sides, and make would have to upload
  through a port-forward.
- *A one-time token generated by the caller and passed in the Job's environment.*
  Anyone who can read Jobs reads the token. Passing it in a Secret instead needs
  Secret create rights for the caller. The projected token needs neither, costs the
  server one TokenReview, and is bound to the ServiceAccount.
- *Bake the package into an image.* That means a registry push per upload.

### 3. The result: termination message, logs, exit codes

The Job has `backoffLimit: 0` and `restartPolicy: Never`, so a failure is final and
visible. Running it again is the recovery the existing specs promise: a deploy run
again after an interrupted one replaces the validation again.

The container writes its result as one JSON object to `/dev/termination-log`
(`terminationMessagePolicy: File`). Kubernetes caps a termination message at
4096 bytes and silently truncates beyond that. The result therefore holds only
fixed fields:

```json
{"contract":1,"target":"model","action":"import","dryRun":true,
 "outcome":"succeeded|failed|busy|rejected|invalid|precondition",
 "package":{"name":"…","version":"…","digest":"sha256:…"},"requestedBy":"…",
 "step":"…","message":"…",
 "validation":{"decision":"unchanged|replace","job":"…","fingerprint":"…"},
 "model":{"entities":0,"create":0,"update":0},
 "lease":{"holder":"…","since":"…","tookOverFrom":"…"},
 "truncated":false}
```

Lists (entity ids to create or delete, the knowledge keys tombstoned) go only to the
log. The writer builds the object and checks that its UTF-8 length is at most
4096 bytes. If it is longer, which only `message` and the names from the package can
cause, it shortens `message`, then `package.name` and `package.version`, to fit, and
sets `"truncated": true`. The complete object is always the last log line, prefixed
`kms-deployer result: `. A caller therefore never parses a cut-off JSON.

Logs: every step writes `kms-deployer: <step> started` and
`kms-deployer: <step> completed|failed: <reason>`, with a UTC timestamp. The
existing scripts' output passes through unchanged in between.

Exit codes:

| Code | Outcome | Meaning |
|---|---|---|
| 0 | `succeeded` | Done, including a dry run and an unchanged validation |
| 1 | `failed` | A step failed; `step` names it, and the target is as the existing specs say for a failed deploy |
| 2 | `invalid` | Invalid parameters; nothing was done |
| 3 | `rejected` | The package was not fetched, did not match its digest, or did not verify; nothing was changed |
| 4 | `busy` | Another deploy of the same target holds the Lease; nothing was changed |
| 5 | `precondition` | Nothing to do: a package without a main model to import; nothing was changed |

Alternatives:

- *Only exit codes and logs.* A GUI would have to parse logs for the dry-run counts.
- *A result ConfigMap per run.* The Job would need ConfigMap create rights for
  arbitrary names, and old results would need cleanup. The termination message is
  read with the pod, which a caller watches anyway.
- *Annotations on the Job.* That would need Job patch rights for the deployer.

### 4. One deploy per target: a Lease

Each target has a `coordination.k8s.io/v1` Lease: `kms-deployer-validation` and
`kms-deployer-model`. The Job takes its target's Lease before it fetches the
package, with:

- `holderIdentity` = `<job name>/<pod name>`;
- `leaseDurationSeconds: 60`, renewed every 20 s by a background loop in the pod for
  as long as the entrypoint runs.

It releases the Lease (clears the holder) when it ends, whatever the outcome.

- **A second caller while the Lease is held and fresh:** the Job ends at once with
  exit code 4 and outcome `busy`. `lease.holder` and `lease.since` name the holding
  Job, and nothing has been changed. Callers do not queue; the GUI shows "a deploy is
  running" and offers to follow the holder's log.
- **A stale Lease** (the holder's pod was killed, evicted or OOM-killed mid-deploy).
  A Job may take it over when:
  - `renewTime + leaseDurationSeconds` has passed, or
  - the holder's pod does not exist or is not `Running`. That check is immediate,
    so a GUI need not wait for expiry after a crash it has seen.

  The takeover is an update conditioned on the Lease's `resourceVersion`, so two
  Jobs racing for a stale Lease produce exactly one holder. The new holder logs and
  reports `lease.tookOverFrom`. What the dead deploy left is then repaired by the
  deploy itself:
  - for `validation`, an interrupted deploy leaves no fingerprint, so the next one
    replaces (`shacl2flink/validation-deployment`, *After an interrupted deploy*);
  - for `model`, the import is idempotent: the next import writes every entity
    again, and nothing of the dead one needs repair.
- Both targets have their own Lease, so a model import can run while a long
  validation deploy runs. The resync keeps its own mark in `platform-watchdog-state`
  as before; it also guards host-side resyncs, which take no Lease.

Alternatives:

- *Rely on the resync's mark.* It covers only the replace path of `validation`, not
  the unchanged path, an undeploy or the model target.
- *A ConfigMap lock.* The Lease has the same semantics with a well-known type, and
  `kubectl get lease` shows it.
- *One Lease for both targets.* A simpler rule, but a model import would be blocked
  for the length of a resync, which is up to an hour on a large platform.
- *No Lease for the model, since the import is idempotent.* Each import is, but two
  imports of different packages at once are not: their batches interleave, and an
  entity both name ends with the values of whichever batch came last, entity by
  entity. The broker would then hold a mix that neither package has. With the Lease
  the end state is always that of one whole import after the other, and a GUI gets
  a clear `busy` instead of a silent mix. It costs one Lease object and a get, update
  and renew per run.

### 5. The model target

**What is deployed.**

- The entities of the package's own model-instance role (`contracts/kms-package`).
  For a format-2 package, that means the role at its own root; the components'
  models are not read.
- Entities with the same `id` in several documents are merged.
- For each entity, attribute and `datasetId` (none = the default instance), sub-attributes
  included, only the most recent instance is kept. This uses the platform's rule, the one
  validation reads (`semforge.ngsild.timestamps`): the greatest `observedAt`, with an
  unstamped instance counting as now. The SDK's `collapse_for_broker` applies it, and the
  SDK's broker export uses it as well. Ties are refused, as the SDK refuses them (the package
  is `rejected`, naming them), because the broker would keep an arbitrary one.
- Each entity's `@context` is set to the package's published context, as the SDK's broker
  export does. The broker resolves it (`contracts/context-broker`, *Remote contexts*). A
  package without a published context keeps the contexts its entities name.

Alternatives: *expand offline (PyLD) and send with the core context only.* That would add a
runtime dependency and diverge from the SDK's broker export, which is the form the package
author tested.

**Import.** One action, `import`, with no deployment state:

1. Read which of the model's entity ids exist: one read by id each.
2. Log each id as `create` (not in the broker) or `update` (in the broker), and count
   them. A dry run stops here.
3. Batch upsert (`options=update`) every entity of the model, in id order, in chunks.
   A missing entity is created; an existing one gets the attributes the model names
   overwritten and keeps the rest, such as attributes devices write. A refused
   entity fails the step, naming it.

Nothing is deleted, and nothing is recorded: importing the same package again
leaves the broker as one import did, and importing a smaller package leaves the
entities only the earlier one named. A package whose own model-instance role holds
no entity ends with exit 5 `precondition` before any request.

This replaces an earlier draft of this change, made for the data explorer's
import, with deploy, undeploy, an ownership record of created entities in
ConfigMaps (`kms-model-deployment`), write-ahead `pending` ids and `unconfirmed`
entities after a crash. That design could delete exactly what it created, but a
GUI that imports a package as data does not need to remove it again, and the
record was state the platform would have to keep consistent with the broker.

**Auth.** A confidential Keycloak client `kms-deployer` with a service account and
the realm role `Factory-Admin` is created by the Keycloak chart, like
`ngsild-updates`. Its secret is `keycloak-client-secret-kms-deployer`. Only the
deployer's ServiceAccount may read it (Role with `resourceNames`). The realm import
applies only when the realm is created, so on an installed platform a post-upgrade
hook of the Keycloak chart creates the client through the admin API, once.

Alternatives:

- *Deploy and undeploy with an ownership record* (the first design, above): more
  state and failure modes than an import needs.
- *`options=replace`.* That wipes the attributes devices wrote until their next
  update.
- *Write through Kafka (`iff.ngsild-updates`).* Asynchronous, with no per-entity
  answer, so a refused entity could not fail the Job.
- *Reuse the `ngsild-updates` client secret.* Shared credentials, and no way to tell
  the deployer's requests apart in Keycloak.

### 6. ServiceAccounts, roles and admission

All objects are namespaced (`iff`) except one ClusterRole: `get` on the Namespace
`kube-system` only, which the charts it deploys read with `lookup` to tell a cluster
from `helm template`. The chart
`helm/charts/kms-deployer` installs:

- **ServiceAccount `kms-deployer`** and **Role `kms-deployer`**. The rules are
  enumerated from what the deploy scripts call:

  | Resource | Verbs |
  |---|---|
  | configmaps | get, list, create, update, patch, delete |
  | secrets | get, list, create, update, patch, delete (helm keeps its releases in Secrets, and the shacl chart has none of its own) |
  | beamsqlstatementsets, beamsqltables, beamsqlviews, flinkpythonudfs (industry-fusion.com) | all verbs |
  | flinksessionjobs | get, patch |
  | kafkatopics (kafka.strimzi.io) | get, list, create, update, patch, delete |
  | deployments, deployments/scale | get, list, patch, update |
  | pods | get, list, watch, delete |
  | pods/log | get |
  | endpoints, services | get |
  | cronjobs | get |
  | jobs | create (the watchdog's run) |
  | leases | get, create, update (two `resourceNames`) |
  | pods/exec | create, only on the named Postgres and Kafka broker pods (`resourceNames`) |

  There is no `pods/portforward`: in the pod, Alerta, Flink REST and Fuseki are
  reached at their service addresses (decision 8).
- **Role `kms-deployer-caller`**, for a GUI backend's ServiceAccount to be bound to:
  - jobs: create, get, list, watch, delete;
  - pods: get, list, watch;
  - pods/log: get;
  - configmaps: get, with `resourceNames` `kms-deployer-job`,
    `shacl-validation-fingerprint` and `kms-deployer-prepared` (decision 15);
  - leases: get.

  There is no `pods/exec`, so a GUI uses the `url` source. The chart binds the
  ServiceAccounts listed in `kmsDeployer.callers`.
- **ConfigMap `kms-deployer-job`**, the Job template: image, command, ServiceAccount,
  volumes (`emptyDir` `/package`, projected token), resources and defaults
  (`HELMFILE_ENVIRONMENT` of the platform, timeouts). make and a GUI fill in the
  parameters and the name, so neither hard-codes the image.
- **ValidatingAdmissionPolicy `kms-deployer`**, with its binding to the namespace:
  - A Job or Pod whose `serviceAccountName` is `kms-deployer` is admitted only with
    the template's image and command, its volumes, no `hostPath`, no privileged or
    added capabilities, and no other containers.
  - A Job created by one of `kmsDeployer.callers` is admitted only with the
    ServiceAccount `kms-deployer`.

  This closes the escalation that a "create jobs" right otherwise opens: running
  arbitrary code with the deployer's rights, or with another ServiceAccount of the
  namespace.

Alternatives:

- *ClusterRole with broad rights* (what an administrator's kubeconfig has): not
  least privilege.
- *Run as the operator's or watchdog's ServiceAccount:* mixes duties, and those
  have rights the deployer does not need.
- *No admission policy:* any caller who may create Jobs could run arbitrary code
  with the deployer's Secret and exec rights.

### 7. `make flink-deploy` and `make flink-undeploy` run the Job

`flink-deploy` becomes a wrapper (`kms_deployer_run.sh`) that:

1. Makes an archive of what it deploys today:
   - `KMS` with a `kms.yaml` is packed with the SDK's packer, without the
     published-version check. A development build may deploy a changed published
     version; the digest still identifies exactly what was deployed.
   - `SHACL`/`KNOWLEDGE`/`MODEL` given separately (the e2e targets'
     `E2E_KMS_VARS`) are first put into a throwaway package with
     `name: adhoc, version: 0.0.0, format: 1`.
2. Renders the Job from the `kms-deployer-job` template:
   - `PACKAGE_SOURCE=copy`;
   - the target and action;
   - the build settings the Makefile honours today (`SPARQL_ENGINE`, `SHARED_JOINS`,
     `AGGREGATE_HORIZON`, `AGGREGATE_VERSIONS`, `NOROCKSDB`, `CHECKPOINT`,
     `HELMFILE_ENVIRONMENT`), passed through an allowlist.
3. Creates the Job, waits for its pod, copies the archive in and writes the marker.
4. Follows the log and exits with the Job's exit code.

`flink-undeploy` does the same, with no package for the validation target. The
e2e targets keep calling `flink-deploy` and `flink-undeploy`, so the K8s shards that
deploy a validation exercise the Job. The deploy check
(`bats test-shacl-flink-deployment`) runs inside the Job as part of the validation
target, and also stays usable from the host.

The image must be in the cluster's registry before `flink-deploy`: CI builds it with
the other images, `test/build-local-platform.sh` pushes it to the local registry,
and the platform's helmfile installs the chart. The wrapper fails with a clear
message if the template ConfigMap is missing ("install the kms-deployer chart").

Alternatives:

- *Keep the host-side recipe for make and use the Job only for the GUI:* two
  paths, and the GUI's would be the untested one.
- *Mount the checkout into the pod (hostPath):* works only on k3d, and the
  admission policy forbids it.

### 8. The resync's clients in the cluster (#1325)

`shacl_resync.sh` gets `KAFKA_MODE`:

- **`direct`**: `kafka_tool` and `kafka_feed`, and the delete-records call, run the
  local `bin/kafka-*.sh` against `KAFKA_BOOTSTRAP`
  (default `my-cluster-kafka-bootstrap:9092`), with a heap that is bounded by the
  Job's own memory limit (`KAFKA_HEAP_OPTS`, default `-Xmx384M`; container limit
  2Gi, which the Python build of a large package needs before the clients run).
- **`exec`**: the existing path into the broker.
- **`auto`** (default): `direct` when the clients are installed and the bootstrap
  service answers, else `exec`. It logs which mode was chosen.

The Job always runs `direct`. A host-side `make shacl-resync` on a laptop without
the clients keeps `exec`, as the fallback the issue allows.

The same applies to the HTTP services. `validation_job.sh` and `fuseki_kms.sh` use
the service addresses (`alerta:8080`, `flink-jobmanager-rest:8081`, `fuseki:3030`)
when they run in the cluster (`KUBERNETES_SERVICE_HOST` set), and a port-forward
otherwise. This is what lets decision 6 drop `pods/portforward`.

Alternative: *a client pod per resync step* (the issue's first suggestion). It needs
pod create rights and one pod start per call, while the Job's own pod is already a
client pod.

### 9. What is deployed can be read without a Job

- `deploy_validation.sh` writes `package.name`, `package.version` and
  `package.digest` beside `fingerprint` and `job` into
  `shacl-validation-fingerprint`. They are written at the same time as the
  fingerprint, so they are kept only for a consistent validation, as the existing
  requirement says.
- The model import keeps no state (decision 5); its result and log are its report.

A GUI reads the fingerprint ConfigMap with the caller Role.

### 10. A build is reproducible

The "unchanged" decision is only as good as the fingerprint, and the fingerprint
is only as good as the build: the same package must compile to the same files.
It did not. The compiler numbers constraints in the order of its rows, which it
sorts by their stringified bindings; the blank nodes the parser makes sort in
document order (one prefix per parse and a counter), but the ones the compiler
mints itself -- the copies of a node shape applied to a relationship's object, the
value shape of a unit code -- were rdflib `BNode()`s with a random label. A large
OPC UA package got a different fingerprint in every build, so a redeploy of it
was always a replacement and a dry run never said "unchanged".

A minted blank node is now labelled after its origin, with the first serial the
graph does not yet hold (an IRI origin by its digest). It sorts next to its
origin, the same in every process. Only constraint ids that were random before
change; the alert texts do not contain them.

### 11. Who asked: the environment variable `REQUESTED_BY`

A caller names who asked for a run in the container's environment variable
`REQUESTED_BY`, and in no other way. The Job logs it at its start
(`kms-deployer: <target> <action> requested by <who>`) and reports it as
`requestedBy` in its result, cut to 256 characters (and shortened after the
package's name and version when the result would exceed 4096 bytes). `make`
passes the caller's `REQUESTED_BY`, else `make@<host>`.

An earlier draft named a Job annotation `kms-deployer/requested-by` as well.
The variable wins:
the container reads it without any right, while a Job's annotations reach neither
the pod nor its downward API, and reading the Job would need `jobs get` for the
deployer. Annotations are ignored.

### 12. The same content packs to the same archive

The deployer identifies a package by its package digest, the SHA-256 of its
`SHA256SUMS`. The SDK's packer already writes a reproducible archive: entries
sorted by path, the 1980 timestamp, mode 0644, no directory entries, and the
digest is independent even of the zlib build. A test packs the same content twice,
from directories with other times, modes and creation order, and compares the
bytes; it does the same for the loose files of the e2e targets.

A package deployed with `make flink-deploy KMS=<dir>` can get another digest
than the released archive of the same version. The cause is not the packer:
such a directory was unpacked from the release and edited since, and still
names the released version. A development build may deploy such a directory (decision 7), so packing
does not refuse it. It warns instead, when the directory holds a `SHA256SUMS`
that its members no longer match:

```
warning: <dir> changed since it was packed: <name> <version> was packed as sha256:<a>,
this is sha256:<b> (differs: model-instance.jsonld, shacl.ttl, …)
```

Alternative: *refuse a changed published version* (what `semforge pack` does). It
would stop the edit-and-deploy loop on a laptop, which is what `make flink-deploy`
is for.

### 13. shacl2flink reads a package only through the SDK

A GUI deploy of a valid package whose model is grouped under
`model/` (`contracts/kms-package`, "Model grouped under model/") broke: the
deployer verified it with the SDK, and the Job's `make build` then failed, since the Makefile
looked for `model-instance.jsonld` at the root only. It had its own copy of the
package rules (a role as a file or a directory), and copies drift.

So the Makefile no longer knows them. `semforge assemble`, which already turned
a package with components into one plain package, takes every package: a plain
one is only laid out again (`shacl/` and `knowledge/` with the files byte for
byte, every model document in one `model-instance.jsonld`, the entities and
their context unchanged). The Makefile always builds from that form, through
`assemble_kms.sh` and its cache, and reads that one layout. A package the SDK
refuses fails the goals that read it with the SDK's reason; a missing package
fails nothing else, since the Job's undeploy and the resync read none and the
image has no `kms/default`. `make flink-deploy` hands the Job the package
itself, not the assembled form: the Job verifies, assembles and reports the
digest of what was released.

`KMS` itself is never replaced by the assembled form (`KMS_BUILD`). A first
version did, and a GUI dry run then failed: `validation-deploy` runs
`clean`, which deletes `merged-kms/`, and then a nested `make helm`, which
inherited the replaced `KMS` from the environment (as the Job sets it) and
found it gone. Now every nested make assembles again from the package. A dry
run also no longer runs `test-flink-is-deployed`: nothing was deployed, and
with no validation running the check failed the dry run.

Alternative: *the Makefile resolves the roles itself* (the first fix). It works
until the contract changes, and is a third reading of the package beside the
SDK and the deployer.

### 14. A dry run of what is deployed answers at once

The GUI dry run of a large package took 3m50s, nearly all of it the build.
Most dry runs concern the package that is deployed. So a deploy keeps, beside
the fingerprint, a build key: the SHA-256 of the image's `BUILD_ID` (the hash
of its build inputs, shacl2flink, the SDK and helm, written when the image is
built) and the settings that change the build (`SPARQL_ENGINE`,
`SHARED_JOINS`, `AGGREGATE_*`, `NOROCKSDB`, `CHECKPOINT`, the helmfile
environment). A dry run first asks `deploy_validation.sh` with
`KNOWN_ONLY=true`: when the kept package digest and build key are its own and
the kept job runs with all its tasks, it reports `unchanged` with
`cached: true`, before make parses the package. Otherwise (exit 3) it builds as
before. A real deploy always builds: an unchanged one re-applies the release,
the Fuseki graphs and Kafka Connect, the repair path, which needs the build.

The image's `BUILD_ID` rather than its digest: a rebuild from the same sources
keeps the cache, and the pod needs no right to read its own image.

Keeping a build for later deploys: see 15.

The Job also requests one CPU (limit two) by default instead of a quarter: on
a busy node the build ran three times slower. An environment may set other
resources (`kmsDeployer.resources`).

### 15. A package is built once, when it is uploaded

The target: a click on deploy runs the validation in about a minute. The
build (assembly and the Python build, ~50–70 s for a large package) and the
package check (~20 s with rdflib) were most of a deploy before the cluster
changed at all. So the GUI's verify Job, at the upload, also builds:

- `TARGET=package ACTION=verify` (no Lease, never a dry run) fetches and
  checks the package as a deploy does. A rejected package (exit 3) is not
  built. Then `make validation-prepare` assembles and builds once and puts
  what a deploy reads into one directory (`prepared.sh`): `output/` without
  the SQLite files, the rendered chart, the merged shapes and knowledge. The
  Job packs it (tar.gz, ~2 MB for a large package), PUTs it to
  `PREPARED_URL` with its projected token (audience `kms-deployer-package`,
  as the package download) and the header `X-KMS-Build-Key`, and records
  `{build, sha256, size, at, job, name, version, fingerprint}` under the
  package digest in the ConfigMap `kms-deployer-prepared`; only the latest 50
  are kept. `fingerprint` is what the deploy of this build compares with the
  kept one (`FINGERPRINT_ONLY=true ./deploy_validation.sh`), so a GUI shows
  "unchanged" or "replace" at once, without a dry-run Job: same fingerprint
  as `shacl-validation-fingerprint` and the entry's `build` is the current
  key → unchanged (the deploy still checks that the kept job runs), else
  replace. A build without a valid fingerprint is not prepared. A build
  or upload that fails does not reject the package: the result says
  `prepared: false` with `prepareMessage`, and a deploy builds as before.
- A validation deploy or dry run with `PREPARED_URL` uses the stored build
  only when the entry for `PACKAGE_DIGEST` exists, names the Job's build key,
  and the download has that key in its header and the recorded size and
  SHA-256; it unpacks only regular files and directories inside its
  directory. Then it fetches, checks, assembles and builds nothing:
  `make validation-deploy` with `PREPARED` restores the output and the chart
  and deploys. Otherwise it logs `prepared build not usable: <why>` and
  builds as before. The result says `prepared: true|false`.
- The package's server (XANA) keeps the object next to the package and
  deletes it with the package. It need not be trusted: only the deployer's
  ServiceAccount writes `kms-deployer-prepared`, and callers may only read it.
- The current build key is the key `build` of that ConfigMap. The chart
  cannot render it (it hashes the image's `BUILD_ID`, and an image may be
  pushed under the same tag), so a post-install/post-upgrade hook Job
  (`ACTION=build-key`) records it, and every Job of the deployer records its
  own at its start. A GUI prepares its packages again when the key changes.
- An image pushed under the same tag without a chart upgrade runs no hook, so
  `build` names the earlier key until the next Job of the new image. A deploy
  is still right, since it uses a prepared build only with its own key; only
  what a GUI shows is stale. So `make kms-deployer-build-key`
  (`kms_deployer_run.sh package build-key`) runs the `build-key` Job by hand,
  and the chart's README says that an image-only update needs it.
  Alternative: *a long-running pod that records the key when it starts.* An
  always-on component for one ConfigMap key, and it would still need a restart
  on an image push under the same tag.
- `make flink-deploy KMS=<dir>` is unchanged: no `PREPARED_URL`, a full build.

Alternatives: SeaweedFS (S3), as proposed in 14: credentials, a bucket, a
lifecycle, and the deploy path would depend on it. A PVC: ReadWriteOnce on
k3d, so the Jobs would have to share a node, and a lifecycle of its own.
Keeping a verdict alone (no build) saved only the check.

### 16. A replace empties iff.rdf

`iff.rdf` is not compacted (`cleanup.policy=delete`, retention one day, but
`segment.ms` seven days, so retention rarely deletes), and a new validation
job reads it from its earliest offset. Every re-snapshot and every replace's
tombstones pile up: on a local cluster a replace read 4.45 M records for a
package of 5.6 k triples, and the wait step took 230 s instead of its ~60 s floor. A
measurement of eleven replaces (2026-12-09) showed: up to ~2.8 M records the
wait stays at its floor; beyond it grows steeply; the HashMap state backend
does not help (230 s at 3.2 M). So the stop step of a package replace also
empties `iff.rdf` (the old job is stopped; nothing else reads the topic's
history): the new job read 11 k records for the small package, the
re-snapshot step took 22 s instead of 39 s, and the wait stayed at its
floor. The removed-knowledge step stays: a Connect restart may re-send the
old table between the emptying and the drop, and those keys get their
tombstones. A first package leaves the topic alone. The topic's retention
itself is a separate issue.

### 17. A deploy says when the validation runs

A real deploy holds its Lease until the re-snapshot and the alerts are done,
which on a large platform is minutes after the new job runs. A GUI wants to
show "running" as soon as the job validates. So the resync logs, when the
deployer asks for it (`KMS_DEPLOYER_PROGRESS`, real deploys only),
`<UTC time> kms-deployer progress: {json}` with `phase` `catching-up` once the
job runs the package (with its id and the step), then `snapshots-done`,
`consumers-quiet` and `alerts-posted`. The result, the Lease and the exit code
stay those of the whole deploy. Every step's `took` line names its start and
end, and the steps that reset Core Services and install a package time their
parts, so a slow deploy shows where its time went.

To shorten that wait, a replace writes the new package's tables while Core
Services restarts (`RESYNC_INSTALL_TABLES`: `make deploy-install-tables`, then
`deploy-install-chart` once Core Services reads again), and writes the
tombstones of the removed knowledge after the new job runs, at the start of
the re-snapshot step, while the validation is still marked degraded.

Alternative: *a second Lease or ConfigMap for "running".* State to keep
consistent; a log line costs nothing and a caller follows the log anyway.

### 18. The package check parses Turtle strictly

The package check parsed Turtle with rdflib, ~20 s for a large package, most
of a verify Job. It now parses with Oxigraph (`pyoxigraph`, the version
shacl2flink pins), 40 times faster on the Turtle of the repository's packages,
with the same verdict on every one. Oxigraph also refuses what rdflib only
warned about and parsed anyway: invalid IRIs, a literal as subject, a number
such as `1.2.3`. That is not Turtle and would break later, so the check
refuses it now, naming the file, as it names any document that does not
parse. `pyoxigraph` becomes a dependency of the SDK (MIT or Apache-2.0).

Alternative: *Oxigraph first, rdflib for what it refuses.* Keeps the lenient
verdict, but a package then verifies and fails later in the build.

### 19. The stop step empties the topics in one call per tool

Every Kafka tool is a JVM start of seconds, and the stop step of a package
replace ran a topic list, an end-offset read, a deletion and a check per
topic, about 16 calls. It now lists the topics once, reads the end offsets of
all of them with one `kafka-get-offsets` call, deletes all records with one
offsets file, and checks every partition's start with one call per poll. The
same topics are emptied to the same offsets; a topic without partitions, a
failed deletion or records left fail the step and name the topic. The step
logs when the job stopped and each topic was emptied.

## Conflicts with existing specs

- `shacl2flink/validation-deployment`, *The fingerprint is kept only for a
  consistent validation*: unchanged. The package identity is added to the same
  ConfigMap under the same rule (MODIFIED delta adds a requirement, it doesn't
  change one).
- `shacl2flink/alert-resync`: the steps and guarantees are unchanged; only where the
  Kafka clients run changes (ADDED requirement).
- `ci/pull-request-tests` names `flink-deploy` as what the shards run. It stays true,
  so no change is needed.
- `contracts/kms-package`, *A package is invalid* (a document of a role that
  does not parse): the package check now parses Turtle strictly (decision 18),
  so Turtle that the check only warned about before is refused. ADDED
  requirement; the earlier ones are unchanged.
- `contracts/context-broker` lists "KMS loading" as relying on upsert. The model
  target is that consumer, and uses only operations the contract names.

## Risks

- **Image size** (JRE, Kafka clients, Python, helm). Expected ~600 MB. It is pulled
  once per node, and the e2e already builds images of that size.
- **Secrets rights** are broad within the namespace, because helm stores releases as
  Secrets. Mitigated by the admission policy: only the deployer's own code runs with
  them.
- **The `HELMFILE_ENVIRONMENT` and values of a platform** are those baked into the
  image (as today they are those of the checkout). A platform with local value
  overrides must build its image from its checkout, as it runs make from it today.
- **Kafka client version skew:** the clients are pinned to the broker's version in
  `helm/charts/kafka`, and a bats test checks it.
