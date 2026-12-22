# Release Notes

## v1.0.0

DigitalTwin 1.0.0 is the first official release of the IndustryFusion
platform. It validates machine data against a semantic model in streaming:
NGSI-LD entities arrive over MQTT or the context broker, Apache Flink checks
them against the SHACL shapes and SPARQL rules of a KMS package, and every
violation becomes an alert in Alerta.

XANA-AI-PDT, its operator interface, has releases of its own; each names the
DigitalTwin release it needs.

### What the platform does

#### Validation

- **SHACL in streaming.** Shapes are compiled into Flink SQL (shacl2flink). The
  same compiler builds a SQLite version, which gives the same verdicts offline.
- **Typed values.** Values are typed as JSON-LD 1.1 types them, the same way in
  Flink, in SQLite and in the SDK:
  - numbers compare by value, strings by their text, booleans as booleans;
  - `sh:datatype`, `sh:in`, `sh:hasValue` and `sh:class` (also met by an
    instance of a subclass) are checked;
  - the connectives `sh:not`, `sh:and`, `sh:or` and `sh:xone` are judged per
    instance over an attribute's values.
- **SPARQL constraints and rules.**
  - Knowledge such as `rdfs:subClassOf*` is resolved when the package is
    compiled.
  - `CONCAT`, `STR`, `BIND` and `OPTIONAL` patterns compile.
  - `sh:deactivated` switches a constraint or rule off.
  - The build stops and lists every SPARQL constraint or rule it cannot
    compile, with its location, so nothing is left out silently.
    `make check-queries` lists them without a build.
- **Deploying again is safe.** A deployment computes a fingerprint of the
  package. Deploying the same package over a running validation keeps the job
  and counts nothing twice.
- **Sustained throughput.**
  - The validation keeps up without a state time-to-live, and aggregates over
    history read a bounded time horizon.
  - Each check reads its join chain once for all of its constraints.
  - An optional high-throughput profile is enabled with
    `install-platform.sh -e`.
- **Fast builds.** Large packages compile in about a minute.

#### Alerts

- **Settled alerts.** The validation works in 100 ms batches. Core Services
  forwards an alert only once it has settled, so a value sent again unchanged
  changes nothing in Alerta.
- **Resync.** `make shacl-resync` brings the open SHACL alerts in line with
  what the validation finds now.
- **Platform watchdog.** It raises an alert in Alerta for:
  - a validation state that no longer matches the data;
  - a Kafka Connect connector that fails, or a source partition that stops
    reading;
  - a validation job or Core Services that is missing, stopped or restarting in
    a loop;
  - an Alerta that accepts no alerts;
  - a bridge without a Kafka producer.

#### Data ingest and the context broker

- **The broker contract.** The context broker follows NGSI-LD,
  ETSI GS CIM 009 V1.9.1. Scorpio is built from the IndustryFusion fork, branch
  `scorpio-v6.0.2`.
- **Updates.** Every update goes through a batch merge that keeps `unitCode` and
  sub-attributes.
- **No data lost during outages** of Kafka, the database, Kafka Connect or the
  broker:
  - the bridges retry until they can deliver;
  - the history has no gaps;
  - changes made while Kafka Connect is down are passed on when it is back;
  - failed connectors restart by themselves.
- **Change data capture.** It runs on Debezium 3.1.3.Final.
- **MQTT access.** Refused logins are rate-limited per username. A factory
  user may use only the notification topics of its own realm.
- **Broker egress.** The broker's outgoing connections are limited by a
  NetworkPolicy, and notification connections have time limits.

#### KMS packages and the SemForge SDK

- **The KMS package format.**
  - A `kms.yaml` descriptor, with knowledge, shapes and model, each as one file
    or a directory of files.
  - Packages can build on other packages (components).
  - Release records are append-only, and only tested versions are published.
- **The `semforge` command line.** It creates, checks, tests, versions, packs,
  compacts and publishes a package, offline.
  - `semforge test` runs the package's test cases. A case fails until it
    asserts what it shows.
  - `semforge add` brings existing ontologies, shapes and entities into a
    package.
  - A getting-started guide and a command reference generated from the
    command line's own help document it.
- **The VS Code editor.**
  - Constraints, Model and Knowledge views, with search, pinned and recent
    pages, and a graph view.
  - Test cases can be written from the model; entities can be copied, pasted
    and removed.
  - SPARQL constraints, their messages and switched-off shapes can be edited.
  - Every edit can be undone, and each package keeps its own history.
- **The KMS deployer.** It builds a package once on upload, has the broker
  load the model's contexts, imports the model idempotently and deploys the
  validation.
- **OPC UA tooling.**
  - Nodesets of public companion specifications become a KMS package:
    declaration shapes, placeholder rules, and engineering units as NGSI-LD
    `unitCode`.
  - Prepared rule sets, starting with `uarules-core` and its EURange rule.
  - A tutorial goes from nodesets to live values.

#### Identity

- **Keycloak 26.8.3**, online and air-gapped.
  - Every token carries `sub`.
  - Offline tokens have a maximum lifespan: 365 days for devices, 30 days for
    other clients.
  - Brute-force lockout is on, sessions last 8 h idle and 24 h at most, and
    admin events are kept for 30 days.
- **User management for XANA.** Realm roles, XANA's clients and login theme,
  and an account console where users change their password.

#### Operations

- **Upgrades from v0.10.** They are tested in CI (see below).
- **Kafka topics.** Every platform topic belongs to one Helm release and is
  kept on uninstall. `iff.rdf` is compacted, so no knowledge is lost to age.
- **Bounded snapshots.** The heap a Debezium snapshot can use is bounded.
- **Helm environments.** Every environment renders in CI.

#### Security and supply chain

- **Release files.** Each release carries SBOMs of the repository and of
  every image, `THIRD-PARTY-LICENSES.md` and `NOTICE`.
- **Access inside the cluster.** Flink's services are reachable only from the
  platform's own components, and Fuseki's only from its clients. An
  installation can list further clients.
- **Image contents.**
  - Every image carries its licence files and labels, and an SBOM and a
    provenance record as attestations. Its base image is pinned by digest, and
    a label names that digest.
  - Docker Hub gets the image that was tested, digest for digest.
  - The flink-sql-gateway image ships no compiler, linker or `make`. Its build
    fails if one gets in.
  - The Node.js images (flink-sql-gateway, kafka-bridge, the NgsildAgent)
    install their npm packages from the lock files, without development
    dependencies. Their builds fail if one gets in.
- **Source code of the images.** Every release and nightly has a source image,
  `ibn40/digitaltwin-sources:<tag>`, with the source of every package in its
  images whose licence asks for it. It is published before the images; a
  missing source keeps the images back. `/licenses` in each image names it and
  says how to get a source with plain Docker.
- **Image tags.** `latest` is the newest release, `nightly` the newest nightly.
  A release candidate gets only its own tag, such as `v1.0.0-rc1`.
- **Licence headers.** Every source file has one, and Build enforces it.

### Component versions

| Component | Version |
|---|---|
| Apache Flink | 1.20.4 |
| Flink Kubernetes Operator | 1.11.0, in the platform's `flink-operator` image with Core Services; installed with the operator's Helm chart 1.14.0 and its CRDs (#1634) |
| Strimzi operator / Apache Kafka | 0.45.1 / 3.9.0 (KRaft) |
| Kafka Connect image with Debezium | Strimzi 0.45.0 (Kafka 3.9.0) base, Debezium 3.1.3.Final |
| Keycloak | 26.8.3 |
| Scorpio | IndustryFusion fork, branch `scorpio-v6.0.2` |
| PostgreSQL | 14 (Spilo 15 image), postgres-operator 1.9.0 |
| EMQX | 5.8.8, operator 2.2.29 |
| Alerta | 9.0.4 |
| Apache Jena Fuseki | 6.1.0 |
| Velero | 1.16.2 |

### Upgrading from v0.10

`helm/README.md` describes every step, in its sections "Upgrading the
Platform", "Keycloak on Upgrade and Rollback", "Kafka Topics on Upgrade and
Uninstall" and "Debezium on Upgrade and Rollback". In short:

1. **Flink operator first.** Run `bash install_operators.sh flink`, which also
   restarts Core Services from the new version.
2. **Keycloak 25 to 26, before the other charts.**
   1. List the offline sessions that the new lifespans end
      (`./list-offline-sessions.sh`).
   2. Dump the Keycloak database (`./keycloak-db.sh dump`).
   3. Run `bash install_operators.sh keycloak`, then
      `./helmfile -l app=keycloak apply`.
   4. Check the Job `keycloak-xana-identity`.
3. **Velero.** Run `bash install_operators.sh velero`.
4. **The other charts.** Run `./helmfile sync` with the same environment and
   options. All charts carry the platform's version now, so `helm list` shows a
   lower number for Flink and Kafka than before.
5. **The validation.** Deploy it again.

The existing data, users, passwords, clients and devices survive. Kafka
topics are adopted by their releases, and `iff.rdf` becomes compacted. The
Debezium connectors take one full snapshot. The workflow
`upgrade-from-v0.10.yaml` checks this.

A client of your own that reads Flink's REST service, or an XANA in another
namespace than `xana-pdt`, needs an entry in the chart's values first ("Flink
Access on Upgrade").

A rollback of Keycloak goes the documented way back, not by `helm rollback`.
`sql-core` and `shacl` are not rolled back to a revision before 1.0.

### Known limitations

- **Default sizing is for test and debug.** The defaults are single instances,
  and the validation and Core Services share one TaskManager.
  `helm/README.md` ("Sizing") says what a production installation must raise.
  A tested production profile is planned after 1.0 (#1411).
- **The SPARQL ladder engine is alpha** and off by default
  (`SPARQL_ENGINE=ladder`). The classic engine is the default and the fallback.
  The build writes `output/sparql-coverage.json`, which says which queries the
  ladder runs. Variable predicates and some aggregations are not supported yet
  (#1182, #1318).
- **Not checked:**
  - `sh:class` on the elements of a list attribute (the build warns, #1453);
  - counts on value shapes (#1213).
- **PostgreSQL 14** reaches its end of life. The move to a supported version
  is open (#1443).
- **Debezium** stays on 3.1.3 until a race in 3.2 and later is fixed (#1445).
- **Devices** sign in with offline tokens, not keys (#1488).
- **Air-gapped installations** need the NGSI-LD contexts reachable (#1435).
