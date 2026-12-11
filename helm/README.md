# Build and Deployment of Digital Twin Platform
This repo contains Helm charts for deploying the IFF Platform Services.

The Services consist of

* Zalando Postgres Operator
* Strimzi Kafka Operator
* Keycloak Operator
* Scorpio NGSI-LD Context broker with Keycloak integration
* Alerta with Keycloak integration
* Cert-Manager
* Apache Flink Streaming SQL
* SQL scripts for IFF example scenario 
* TimescaleDB and PostRest for generic access


# Building and Installation of Platform Locally

The following setup procedure is executed in the Kubernetes end to end [`test`](../.github/workflows/k8s-tests.yaml) as part of the Continuous Integration procedure. It is tested and regularly executed on `Ubuntu 22.04` and `Ubuntu 24.04`.

---

> **_NOTE_**: All following instructions have to be executed with an account with SUDO permission (i.e. Ubuntu admin user) 

---

The platform has to be prepared only once with the prepare script:
```
(cd ../test && bash ./prepare-platform.sh)
```

After that, the following steps have to be executed (note the round brackets):

```
(cd ../test/bats && bash ./prepare-test.sh)
(cd ../test && bash build-local-platform.sh)
(cd ../test && bash ./install-platform.sh -l -c all)
```

---

> **_NOTE_**: This all can take some time when executed the first time because all the containers have to be downloaded to the local system. Be aware that DockerHub is restricting downloads of anonymous participants.

---

## Building and Installing Behind a Corporate Proxy

If your build/install host requires a proxy for outbound internet access (e.g. a corporate network), export the standard proxy environment variables **before** running any of the scripts above:

```
export HTTP_PROXY=http://your-proxy-host:port
export HTTPS_PROXY=http://your-proxy-host:port
export NO_PROXY=127.0.0.1,localhost,::1,0.0.0.0,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.svc,.cluster.local
```

For a persistent setup, it's recommended to add these to `/etc/environment` on Ubuntu so they apply to every shell session without needing to be re-exported.

**Why this is not a config file setting:** Proxy configuration is intentionally **not** stored in a shared, git-tracked file such as `common.yaml`. The build (docker images, Maven, npm) and deploy (k3d cluster, Helm/helmfile) steps can run on different hosts or networks - each with a different proxy, or no proxy at all - so a single committed value would be wrong for at least one of them. Instead, each host's own OS-level environment is treated as the single source of truth for that host.

**What picks this up automatically:**
* `test/prepare-platform.sh` reads `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` from the environment and configures: the Docker daemon (`/etc/systemd/system/docker.service.d/http-proxy.conf`), the Docker client (`~/.docker/config.json`, so `docker build`/`docker run` inject the proxy into containers automatically), a generated Maven `~/.m2/settings.xml` (Maven does not honor `HTTP_PROXY` env vars on its own), and the k3d cluster nodes (`k3d cluster create -e HTTP_PROXY=...@server:*;agent:*`, since k3d nodes run their own containerd and don't inherit host env vars).
* `helm/env.sh` normalizes the same variables and is sourced by `build-local-platform.sh`, `install-platform.sh`, `install_operators.sh`, `uninstall_operators.sh` and `prepare-airgap.bash`. Since these scripts invoke `docker`, `helm`/`helmfile` (Go binaries that honor `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` automatically for chart repo/registry fetches), and `docker-compose build` as subprocesses, the proxy is inherited consistently without any extra per-tool configuration.
* If `FlinkOperatorWithCoreServices/Dockerfile`'s Maven build steps run behind a proxy, they derive `~/.m2/settings.xml` at build time directly from the `HTTP_PROXY`/`HTTPS_PROXY` build args that Docker automatically forwards once `~/.docker/config.json` is configured as above.

If no proxy environment variables are set, none of the above proxy configuration is applied and behavior is unchanged.



# Accessing Keycloak and Scorpio

1. Login to keycloak with browser using `http://keycloak.local/auth`

   * The username is `admin`, the password can be found by
  
     ```
     kubectl -n iff get secret/keycloak-initial-admin -o=jsonpath='{.data.password}' | base64 -d | xargs echo
     ```
2. Verify that there are 2 realms `master`, `iff`
3. Verify that there is a user in realm `iff`, named: `realm_user`

   * The password for `realm_user` can be found by
     ```
     kubectl -n iff get secret/credential-iff-realm-user-iff -o jsonpath='{.data.password}'| base64 -d | xargs echo
     ```
4. Get token through http://keycloak.local/auth
5. Use ngsi-ld api via `ngsild.local`


# Other Installation Options (Hosted K8s cluster)

1. Activate your Kubernetes cluster and install `kubectl` (`kubens` is also recommended) on your local machine.

   * Install an ingress controller, in case of K3s it is traefik, in other cases, install nginx ingress controller. [Instructions here.](https://kubernetes.github.io/ingress-nginx/deploy/#quick-start)
   * Edit you /etc/hosts file to make sure that `keycloak.local`, `alerta.local` and `ngsild.local` point to the ingress IP of your kubernetes cluster.
   * Make sure that the Pods within your Kubernetes cluster can resolve keycloak.local, if not check if you need to modify local DNS. See test/setup-local-ingress.sh script for example.

3. Install helm with diff plugin, helmfile 0.149.0 and bats in machine from where you are installing Digital Twin PDT:

   ```
   cd helm

   # helm v3.10.3
   wget https://get.helm.sh/helm-v3.10.3-linux-amd64.tar.gz
   tar -zxvf helm-v3.10.3-linux-amd64.tar.gz
   sudo mv linux-amd64/helm /usr/bin/helm

   # helm-diff plugin
   helm plugin install https://github.com/databus23/helm-diff

   # helmfile v0.149.0 in helm directory
   wget https://github.com/helmfile/helmfile/releases/download/v0.149.0/helmfile_0.149.0_linux_amd64.tar.gz
   tar -zxvf helmfile_0.149.0_linux_amd64.tar.gz
   chmod u+x helmfile

   # yq install v4.45.2
   sudo wget https://github.com/mikefarah/yq/releases/download/v4.45.2/yq_linux_amd64 -O /usr/local/bin/yq &&\
   sudo chmod +x /usr/local/bin/yq

   # Install bats version 1.9.0
   wget https://github.com/bats-core/bats-core/archive/refs/tags/v1.9.0.tar.gz
   tar -zxvf v1.9.0.tar.gz
   sudo ./bats-core-1.9.0/install.sh /usr/local
   rm -rf v1.9.0.tar.gz bats-core-1.9.0
   (cd ../test/bats && bash ./prepare-test.sh)
   ```
4. Check if your kubernetes cluster already have cert-manger operator installed or not. You can do similar check to other operator as well as sometime hosted kubernetes may have these operators. eg. like below
   ```
   $ kubectl get namespace cert-manager 
   NAME           STATUS   AGE
   cert-manager   Active   22d
   ```
   If already installed remove/comment  cert-manager operator (other operators) installation in install_operator.sh and  uninstall_operator.sh. Also you can remove from helmfile.yaml
5. (OPTIONAL) Deploy secrets for industry fusion registry if you are going to use a private docker registry

   ```
   kubectl -n iff create secret docker-registry regcred --docker-password=<password> --docker-username=<username> --docker-server=https://index.docker.io/v1/
   ```
## Installation Script
The installation script is located in the `../test` directory. It provides several installation options:
```
Usage: install-platform.sh [-t label] [-c command] [-e environment] [-olsv] <command>
-t:    Define label to apply
-o:    offline installation
-l:    local installation (for test & debug)
-c:    command: apply|sync|all|show|destroy|opinst|opuninst
-e:    helmfile environment (profile) of helm/helmfile.yaml, e.g. default or
       highthroughput; default: $HELMFILE_ENVIRONMENT, else default
-v:    verbose output

```
`-e` picks the profile (see [High-throughput profile](#high-throughput-profile)). The script checks the name against the environments of `helmfile.yaml` before it installs anything, and exports it as `HELMFILE_ENVIRONMENT`, so every helmfile call of the run uses it.

With the `-c` option it can either 
* install `all` by using `-c all`
* install dedicated sub parts by using `-c apply` and additional tag e.g.
   * `-t order=first` installs first part
   * `-t order=second` installs second part
   * `-t order=third` installs third part
   * `-t app=velero` installs velero
   * `-t app=keycloak` installs keycloak
   * etc
* destroy dedicated sub parts by using `-c destroy` and tags, e.g
   * `-t order=first` installs first part
   * `-t app=velero` installs velero
   * etc
* install operators by using `-c opinst`
* destroy operators by using `-c opuninst`

Example 1:
```
bash ./install-platform.sh -c apply -t order=third
```
installs third subpart of platform from external repositories.

Example 2:
```
bash ./install-platform.sh -l -c apply -t order=first
```
installs first subpart where iff specific images are pulled locally and all other images are pulled from external repositories.

## Install with Dockerhub Access

The nightly builds and releases can be found at [Dockerhub](https://hub.docker.com/u/ibn40). To install a specific version, checkout the respective branch, update the tag description and apply the install script. For instance, to deploy version `v0.6.0-beta.1`, edit the file `.env` to contain the respective tag `DOCKER_TAG=v0.6.0-beta.1` and apply the procedure as follows:

      git checkout v0.6.0-beta.1
      (cd ../test && bash ./install-platform.sh -c all)

## Install with Airgap Mode

The Airgap mode works with a locally setup Kubernetes as described [here](#building-and-installation-of-platform-locally) 
Then download all the containers and github repositories locally:

```
(cd ./airgap-deployment && REGISTRY=k3d-iff.localhost:12345 bash ./prepare-airgap.bash)
```
After that, the offline and local deployment works as follows:

```
(cd ../test && bash ./install-platform.sh -lo -c all)
```



## Configure Keycloak.local dns

This is normally done by the platform installation scripts. However, dependent on K8s version, it needs to be done manually. For Keycloak to run properly, it needs to reach keycloak.local (or the defined external keycloak name) from inside of the K8s cluster.


First, find out which node in k3s is used as ingress ip by using `kubectl -n iff get ingress/keycloak-ingress -o jsonpath={".status.loadBalancer.ingress[0].ip"}`

Say the determined IP-address is `172.27.0.2`. Then k8s internal, the keycloak.local has to be mapped to this IP. To do that, edit the coredns configmap of kubesystem:
`kubectl -n kube-system edit cm/coredns`

```
 NodeHosts: |
    172.27.0.1 host.k3d.internal
    172.27.0.2 <your cluster name>
    172.27.0.2 keycloak.local # <= add here the keycloak.local entry
```

restart the `coredns` pod in `kube-system` namespace. Then start a test busybox and make sure you can ping

```
 kubectl -n iff run -i --tty --rm debug --image=busybox --restart=Never -- sh
 If you don't see a command prompt, try pressing enter.
/ # ping keycloak.local
PING keycloak.local (172.27.0.2): 56 data bytes
64 bytes from 172.27.0.2: seq=0 ttl=64 time=0.035 ms
64 bytes from 172.27.0.2: seq=1 ttl=64 time=0.032 ms
64 bytes from 172.27.0.2: seq=2 ttl=64 time=0.032 ms

```

## Kafka Topics on Upgrade and Uninstall

Each platform topic belongs to one release. `sql-core` owns the KafkaTopics `iff.alerts`, `iff.alerts.bulk`, `iff.ngsild-updates` and `iff.ngsild.attributes-insert` (Kafka topic `iff.ngsild.attributes_insert`). `kafka-bridges` owns `iff.ngsild.public.entity`, `iff.ngsild.attributes` and `iff.ngsild.entities`; the retention of `iff.ngsild.entities` is `kafkaBridge.debezium.entityTopicRetention`. A validation (the `shacl` release) declares only its own topics. Every upgrade renders the platform topics, so a topic config changed in the values reaches the existing topic.

The platform topics carry `helm.sh/resource-policy: keep`: helm never deletes them, not even on `helmfile destroy` of their release, because other components read them. To remove them, delete the KafkaTopics by their resource name while Kafka still runs, before destroying the `kafka` release, e.g. `kubectl -n iff delete kafkatopic iff.alerts iff.alerts.bulk iff.ngsild-updates iff.ngsild.attributes-insert`. Once Kafka is gone, Strimzi can no longer remove its finalizer from them.

### Platforms installed before this ownership

On such a platform `iff.ngsild.attributes` may be owned by `sql-core`, `iff.ngsild.entities` by the `shacl` release, and a topic of `sql-core` by no release at all. Before it syncs `kafka-bridges`, `sql-core` or `shacl`, helmfile runs `adopt-kafka-topics.sh` (a presync hook in `helmfile.yaml` and `helmfile-shacl.yaml`): it hands each existing KafkaTopic to its owner and sets `keep` on it, so that the owner's upgrade adopts it and the former owner's upgrade doesn't delete it. `make flink-deploy` goes through that hook.

helm uninstall reads the resource policy from the release's stored manifest, not from the live KafkaTopic, so uninstalling a release that still has an old manifest deletes the topic even after the hook handed it over. Upgrade `sql-core` and `kafka-bridges` with `helmfile apply` before you destroy either of them. `make flink-undeploy` refuses to destroy a validation deployed before this ownership (`check-release-keeps-topics.sh`), because its manifest still declares `iff.ngsild.entities` without `keep`: redeploy it first with `make flink-deploy`, then undeploy it. `helmfile -f helmfile-shacl.yaml destroy` alone doesn't check; run `bash ./check-release-keeps-topics.sh iff shacl iff.ngsild.entities` before it.

Rolling `sql-core` or `shacl` back (`helm rollback`) to a revision from before this ownership is not supported: helm fails with `no KafkaTopic with the name … found`. To go back to older charts, run `helmfile apply` from the older checkout instead. That is an upgrade, and the `keep` on the live KafkaTopics stops it from deleting the topics the older charts leave out. A validation from an older checkout declares `iff.ngsild.entities` again: its `make flink-deploy` deletes the platform's entity topic and recreates it under the `shacl` release, as it did before this ownership.

## Fuseki Access on Upgrade

Since #1370, Fuseki is reachable in the cluster only as [helm/charts/fuseki/README.md](charts/fuseki/README.md) describes. Port 3030 serves only queries; updates and graph writes go to 3031. A NetworkPolicy admits only the ingress controller, the KMS deployer and the listed readers. Before upgrading a platform, check its in-cluster Fuseki clients:

- **XANA:** its backend in the namespace `xana-pdt` keeps reading on 3030 through the default `fuseki.networkPolicy.readers` entry. If XANA runs in another namespace, or its backend pods have other labels, add a matching entry. Otherwise label the pods `fuseki-access: read`, or XANA's value hints stop working.
- **Any other client that reads** at `fuseki:3030` needs the label or a `readers` entry.
- **Any client that writes** moves to port 3031 and labels its pods `fuseki-access: write`.

Clients through the ingress (`https://<fuseki host>/…`) are unaffected.

**A new pod's first connections.** k3s admits a new pod under a NetworkPolicy a moment after the pod starts. So every in-cluster client's first connections to Fuseki may be refused for about a second after its pod starts. `fuseki_kms.sh` (the KMS deployer) waits up to `FUSEKI_WAIT` seconds (30) for Fuseki to answer. XANA's backend has no retry for its Fuseki calls: a value hint asked for in that first second fails once. This is a known effect for readers, and asking again answers. A client of your own should retry a refused connection briefly.

# High-throughput profile

The SHACL validation job keeps its state in **RocksDB by default**. RocksDB runs stable with little memory, which matters on test systems, but it is disk-bound: about 70-120 attribute records/s on k3d.

The high-throughput profile is **opt-in**. It runs the validation job on the **HashMap** state backend, which keeps the state on the TaskManager's JVM heap, with one slot per TaskManager. It is the helmfile environment `highthroughput`, an overlay on `environment/default.yaml` (`environment/highthroughput.yaml`):

| Value | Default | `highthroughput` |
| --- | --- | --- |
| `flink.stateBackend` | `rocksdb` | `hashmap`: no RocksDB option, no incremental checkpoints |
| `flink.checkpointInterval` | `30 s` (only with `CHECKPOINT=true`) | `60 s`, always: HashMap takes full checkpoints only |
| `flink.validationParallelism` | `flink.defaultParalellism` (1) | `2` |
| `flink.taskmanager.slots` | `3` | `1` |
| `flink.taskmanager.memory` (process size) | `2500m` | `4000m` |
| `flink.taskmanager.cpu` | `1` | `2` |
| `flink.taskmanager.managedMemory` | Flink's share (RocksDB needs it) | `280m` |
| `flink.taskmanager.cpuLimitFactor` | `1.0` | `1.0` |

The validation statementset picks its backend when the shacl chart is rendered (`flink.stateBackend` in `values.yaml.gotmpl`), so the same `make helm` build serves both profiles; no separate generator build is needed. Flink starts the TaskManagers on demand, one per slot that a job needs: with the profile that is one for the core services plus `validationParallelism` for the validation.

Measured on k3d with step-1 settings and one model:

| Setup | Throughput |
| --- | --- |
| RocksDB (default) | ~70-120 records/s, disk-bound |
| HashMap, one TaskManager with 3 slots, 2 CPU | ~830 records/s |
| HashMap, 1 slot per TaskManager (2 CPU / 4000m, 280m managed), parallelism 2 | keeps up with ≥1600 records/s |
| HashMap, the same, parallelism 4 | keeps up with ≥4000 records/s |

With RocksDB, 2 slots on one TaskManager stalled, because the 4 mb write-buffer budget comes from each slot's managed memory.

## Deploying the profile

Deploy the platform **and** the validation with the same environment. `HELMFILE_ENVIRONMENT` is read by every helmfile call, including the ones that `install-platform.sh` and `make flink-deploy` run. `install-platform.sh -e highthroughput` sets it for the installation; `make flink-deploy` runs in a shell of its own, so export it there as well:

```
export HELMFILE_ENVIRONMENT=highthroughput
(cd ../test && bash ./install-platform.sh -e highthroughput -c all)
(cd ../semantic-model/shacl2flink && make flink-deploy)
```

To switch an installed platform, undeploy the validation, apply the Flink cluster, and deploy the validation again, all with the variable set:

```
export HELMFILE_ENVIRONMENT=highthroughput
(cd ../semantic-model/shacl2flink && make flink-undeploy)
./helmfile -l app=flink apply
bash ../test/wait-for-flink-jobs.sh 600
(cd ../semantic-model/shacl2flink && make flink-deploy)
```

The validation's fingerprint includes the rendered backend, so `make flink-deploy` replaces a validation that was deployed with the other profile. A validation rendered without the variable on a profile cluster would run RocksDB with only 280m managed memory per TaskManager, too little for its write buffers.

For a site other than `default`, add an environment to both `helmfile.yaml` and `helmfile-shacl.yaml` that lists the site's file and then `environment/highthroughput.yaml`, as `highthroughput` does. Raise `flink.validationParallelism` for more throughput, for example 4 (≥4000 records/s measured). Each parallel instance gets a TaskManager of its own, so plan for `validationParallelism + 1` TaskManagers. Above 4, `pipeline.max-parallelism` rises with it, which changes the key groups of the job's state.

## Sizing the TaskManager heap

The HashMap state lives on the task heap. **Rule: task heap ≈ 6-7 × the size of a HashMap checkpoint, plus a GC reserve.** For example, the heap after GC was about 0.9 GB for a 122 MB checkpoint. The checkpoint size is shown in the Flink UI, or by `/jobs/<job id>/checkpoints` (`latest.completed.state_size`).

The task heap is roughly the process size minus 256m metaspace, 10 % JVM overhead (at least 192m), 10 % network memory (at least 64m), 256m framework heap and off-heap, and the managed memory. With 4000m and 280m managed, that is about 2.4 GB, which is enough for checkpoints up to about 300 MB. If the checkpoints grow beyond that, raise `flink.taskmanager.memory` or the parallelism: the state is spread over the parallel instances by key.

## When not to use it

- **Rules that aggregate over the attribute history with a long horizon** (SUM, MIN, COUNT and so on over the versions of an attribute, rather than over its live value, and with `SPARQL_ENGINE=ladder` every SPARQL query with an aggregate, which runs on the ladder over the history). Their state is bounded on **both** backends: each attribute instance keeps only the versions within its time horizon (`ifa:horizon`, default `flink.aggregateHorizon`: `PT24H`), at most the newest `flink.aggregateVersions` of them (the cap). The bound still grows with the number of attribute instances, the horizon and the cap, so many fast-changing attributes with a long horizon or a raised cap need heap accordingly. Watch the checkpoint size. See "The time horizon of aggregates" in [semantic-model/shacl2flink/README.md](../semantic-model/shacl2flink/README.md#the-time-horizon-of-aggregates).
- **Heavy entity-id churn.** The state keeps one deduplication row per key ever seen, and there is no state TTL, so every entity id that comes and goes adds about 2 KB of heap for good. Many short-lived ids (generated per batch, per run, and so on) add up.
- **Memory-tight systems**, such as small test clusters. This is why RocksDB stays the default.

## The K8s e2e shard

The `flink-throughput` shard of K8s e2e (`.github/workflows/k8s-e2e.yaml`) installs the platform with `install-platform.sh -e highthroughput-ci` and runs the shacl2flink target with `HELMFILE_ENVIRONMENT=highthroughput-ci`. That environment is the profile sized for a GitHub-hosted runner (4 vCPU, 16 GB): `environment/highthroughput-ci.yaml` sets 3 TaskManagers × 1792m, 128m managed memory, and a 0.5 CPU request with a limit of 2 CPU. The shard then runs `make test-flink-throughput-e2e` in `semantic-model/shacl2flink`, which:

1. checks that the job runs as the profile says;
2. runs `test-shacl-flink-scorpio-e2e`, whose results must be those of the default profile;
3. injects 400 attribute records/s for 2 minutes into `iff.ngsild.attributes` and requires the job to catch up within 3 minutes.

The shard runs for changes to the profile, to the Flink chart and to its own test, and with the label `e2e-all`.

# Troubleshooting

1. Keycloak instance not ready or there is no 'iff' realm. Check the keycloak realm import job, it can timeout if the postgres database does not come up on time. You can delete the job and the keycloak operator will automatically create a new one. Afterwards keycloak should come up.
2. Alerta not coming up
   * Error msg in the logs: `alerta.exceptions.ApiError: Could not get OpenID configuration from well known URL: HTTPConnectionPool(host='keycloak.local', port=80): Max retries exceeded with url: /auth/realms/iff/.well-known/openid-configuration`
     * `keycloak.local` url cannot be resolved from within kubernetes, make sure that it is known by the kubernetes dns. For K3s please see #configure-keycloak.local-dns
3. Alerta and/or Scorpio do not resolve keycloak.local

# S3 Backups and (Database) Recovery

By default, the database backups once per day to the internal SeaweedFS S3 storage. It can be configured to backup to another S3 by configuring the s3 object in the `environment/default.yaml` or `environment/production.yaml` profiles like so:

```
s3:
   protocol: 'https' # or 'http'
   endpoint: <S3 Endpoint>
   userAccessKey: <access key>
   userSecretKey: <secret key>
```

The selection of the environment files is dependent to the selected helmfile profile, if no profile is set, the `environment/default.yaml` file is used. In addition, when external S3 storage is used, the built-in object store should be disabled in the profile, create the buckets in external S3 and then update the S3 bucket names in the following sections:

```
objectStore:
   enabled: false
```

```
velero:
  backupBucket: <External S3 bucket name for Velero>
```

```
flink:
  bucket: <External S3 bucket name for Flink>
```

```
db:
  backupBucket: <External S3 bucket name for Postgres>
```

Some Kubernetes Resources which are not easy recoverable are backed up once per day by `velero`.

In case of a database corruption, the database can be recovered from S3 with the following steps:
1. Remove postgres chart: `helmfile -l app=postgres destroy`
2. Switch on database cloning mode in the profile:

   ```
   db:
   ...
      cloneEnabled: true
   ```

3. Clone the database: `helmfile -l app=postgres apply # --set "mainRepo=k3d-iff.localhost:12345" in case you pull images from local`
4. Wait until the postgres pods are up and running
5. Update all other charts: `helmfile apply # --set "mainRepo=k3d-iff.localhost:12345" --set "mainVersion=0.1" in case you pull images from local, adapt accordingly if you are pulling from dockerhub`
6. Recover missing secrets with `velero` by first [installing](https://velero.io/docs/v1.8/basic-install/) it.
7. Listing the `velero` backups and selecting the most recent one:
   
   ```
   velero backup get
   ```
8. Restore backup:
   ```
   velero restore create --from-backup <backup-name> --existing-resource-policy update
   ```
9. Update all charts again `helmfile apply # --set "mainRepo=k3d-iff.localhost:12345" --set "mainVersion=0.1" in case you pull images from local, adapt accordingly if you are pulling from dockerhub`

After that procedure, the database is running and all dependent pods should have been restarted and working with the new password credentials



