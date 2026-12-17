# Digital Twin Shacl to Flink Transformation

This directory contains the translation mechanism from SHACL basee constraints and rules to SQL/Flink.
There are always three ingredients to such a translation, called KMS (Knowledge, Model-instance, SHACL)

- **K**nowledge contains OWL/RDF data, preferable serialized in Turtle
- **M**odel-instance describes the actual instances/objects of the setup. These are described in JSON-LD/NGSI-LD.
- **S**HACL is the W3C standard describing the constraints and rules for the model with respect to the Knowledge.

A first [overview](../datamodel/README.md) and [tutorial](../datamodel/Tutorial.md) can be found in the [datamodel](../datamodel/) directory.

# Table of Contents

1. [Quick Setup](#quick-setup)
2. [KMS Examples & Tutorial](./docs/examples.md)
3. [Supported SHACL Features](./docs/supported-features.md)
4. User Defined Functions
3. [Build and test KMS](#build-and-test-kms)
4. [Deploy Flink-Jobs](#deploy-flink-jobs)
5. [References](#references)

# Quick Setup

## Requirements

- You need to have Python > 3.8
- Virtualenv needs to be installed
- `sqlite3` and `sqlite3-pcre` need to be installed

  ```bash
  sudo  apt install sqlite3 libsqlite3-dev libpcre2-dev
  ```

## Installation

If miniconda installed with python3.10 environment (using prepare-platform.sh), move to step 2 else use below script to install and create python env
### Step 1 :
```bash
bash pyenv_setup.sh
source ./miniconda3/bin/activate
conda create -n py310 python=3.10 -y
```
### Step 2 :
Everytime you are starting a new shell you need to enable the miniconda Virtual Environment which runs python 3.10 sourcing miniconda installation path:

```bash
source ./miniconda3/bin/activate
conda activate py310
make setup
```

## VS Code

Normally VS Code should recognize the virtual environment and ask you if you want to use the virtual environment as you Python interpreter.
If not you can do it manually.
Press `Ctrl + Shift + p` and type `Python: Select Interpreter` and select the virtual environment in the _venv/_ folder.

## Development

Install the development dependencies:

```bash
source ./miniconda3/bin/activate
conda activate py310
pip install -r requirements-dev.txt
```

### Unittests

Run with

```bash
make test
```
## Linting

Run with

```bash
make lint
```


# Build and Test KMS
## Build KMS directory

The build reads a KMS package (see `../kms/README.md`): `KMS ?= ../kms/default`,
the package `kms/default` links to, and `make KMS=../kms/<name>` picks another.
`make prepare-kms KMS_DIR=<dir>` copies `<dir>` (relative to `../kms`) into
that package, which is `kms/example` unless `KMS` says otherwise. Three of its
files are used:

- shacl.ttl
- knowledge.ttl
- model-instance.jsonld

A package may hold its knowledge or its shapes as a directory of files instead
(`knowledge/`, `shacl/`), as the packages generated from OPC UA models do
(`../opcua/README.md`, `owl2kms.py`). The build then merges the directory into
one file under `merged-kms/` first, so `make build KMS=../kms/opcua-pumps`
works like any other package. The merge is made again when a file of the
directory changes, is added or is removed, and each package path has a merge
of its own. A `model-instance/` directory is not read yet.

The default package carries two model instances, and which one to use depends on whether
the model is being compiled or deployed.

`model-instance.jsonld` gives `urn:filter:1` four `hasStrength` values observed
a second apart, all with the same `datasetId`. That is deliberate and is what
you want when compiling: it is a stream of observations of one attribute, so it
exercises the dedup and the aggregations built on it -- resolving many
observations of one `(id, datasetId)` down to the current value. That is what
`attributes_view` does and what the SQLite oracle checks, and it resolves to
`0.6` at `13:52:35`.

`model-instance.scorpio.jsonld` is the same model with that attribute reduced
to exactly that one value, for loading into a live broker. Two clauses of
NGSI-LD ([ETSI GS CIM 009][cim009]) explain why it has to be a separate file:

- **4.5.5.1** -- "If no datasetId is provided, or `"datasetId": "@none"` is
  supplied, it is considered as the default Attribute instance. […] There can
  only be one default Attribute instance for an Attribute with a given
  Attribute name **in any request or response**." The same clause adds that
  there is no multi-attribute support for `observedAt`, so differing timestamps
  do not make the four into distinct instances. As an NGSI-LD *request*, then,
  the four-instance form is not conformant -- which costs nothing offline,
  where nothing is being sent to a broker, and matters only on deployment.
- **4.5.5.3** -- where a `datasetId` is duplicated, "the one with the most
  recent observedAt DateTime […] **shall be provided**". So a broker receiving
  the four is required to resolve them to `0.6`, exactly as the dedup does.

Scorpio does neither: it accepts the payload and returns all four, so the
entity reads back with four values where one was sent. It is not consistent
about it either -- appending those four over an existing `hasStrength` discards
the existing value, so instances sharing a `datasetId` do replace each other
between writes, just not within a single payload.

So: compile from `model-instance.jsonld`, deploy `model-instance.scorpio.jsonld`.

[cim009]: https://www.etsi.org/deliver/etsi_gs/CIM/001_099/009/01.09.01_60/gs_CIM009v010901p.pdf

To build:

```bash
make build
```

As a result, there must be a new directory `output` with the following files included:

- **core.yaml** - SQL-Tables for Flink (Core tables are used independent of concrete SHACL rules)
- **core.sqlite** - SQL-Tables for SQLite (Core tables are used independent of concrete SHACL rules)
- **shacl-validation.yaml** - From SHACL compiled SQL scripts for Flink
- **shacl-validation.sqlite** - From SHACL compiled SQL scripts for SQLite
- **shacl-validation-maps.yaml** - Additional SQL scripts when result is too large to store in  **shacl-validation.sqlite** directly
- **rdf.sqlite** - Knowledge translated to RDF triples for SQLite
- **rdf.yaml** - Knowledge translated to RDF triples for Flink
- **ngsild-kafka.yaml** - Kafka topics used by Flink
- **ngsild-models.sqlite** - translated model-instance.ttl for SQLite (only for SQLite needed)
- **ngsild.sqlite** - SQL tables for the concrete SHACL rules generated for SQLite
- **ngsild.yaml** - SQL tables for the concrete SHACL rules generated for Flink
- **rdf-maps.yaml** - RDF data add-on when data is too much to fit into **rdf.yaml**
- **udf.yaml** - User Defined Functions (UDF) for Flink SQL


## Shared join chain

The property checks and the relationship checks each define one join chain (the entity, its constraint rows, the
attribute at the constraint's depth and the class lookup) and evaluate every constraint kind on it: count, class,
node kind, datatype, `sh:in`, `sh:pattern`, the bounds, the lengths, `sh:hasValue`. By default the chain is read
once and fans out to the kinds in one aggregate, which reports the same alerts with far fewer joins (the kms
example: 123 to 65, the e2e KMS 186 to 70). On synthetic packages of 20,000 constraints the job sustains about four
times the attribute changes per second with RocksDB and almost three times with HashMap. `SHARED_JOINS=0`
(`create_sql_checks_from_shacl.py --no-shared-joins`, or `SHACL2FLINK_SHARED_JOINS=0`) switches back to one branch
per kind, as Flink planned it before. The Flink job's topology differs between the two, so switching either way
needs a fresh start of the validation job (`make flink-undeploy` and `make flink-deploy`, which re-snapshots the
knowledge and the entities); nothing else changes.

```bash
make build SHARED_JOINS=0
make flink-deploy SHARED_JOINS=0
```

## Compile SPARQL: classic or ladder (alpha)

There are two methods to compile the SPARQL constraints (`sh:sparql`) and rules (`sh:rule`) of a KMS:

| `SPARQL_ENGINE` | |
|---|---|
| `classic` (default) | One SQL statement per query. The Flink job grows with the number of queries; up to about 16 this is the cheaper method. |
| `ladder` (**alpha**) | All queries are rows in the `rdf` table, evaluated by one fixed set of joins. The Flink job does not grow with the number of queries. |

```bash
make build SPARQL_ENGINE=ladder
make flink-deploy SPARQL_ENGINE=ladder
```

Pass it to every `make` which builds. Without it the build is `classic`, whatever was deployed before.
`ladder` needs a Flink SQL gateway image with the functions in `FlinkSqlGateway/sparql-udf` of the same release: a
build calls `sparql_match`, for a `FILTER` inside `OPTIONAL`, since #1440.

Both methods report the same, with these differences:

- `ladder` does not support user-defined functions (`statetime`, `hash`), `UNION`, a variable as predicate, property
  paths other than `rdfs:subClassOf*`, `EXISTS`, an `OPTIONAL` of a `FILTER` only, an attribute as `$this`
  (`sh:targetSubjectsOf`), and a `FILTER` on outer variables inside `NOT EXISTS`.
  A shape with such a query falls back to `classic`, all its SPARQL constraints and rules, in the same build: the
  constraints of one shape share one alert. The build names every such shape with the reason. A query `classic`
  does not support either still stops the build.
- Values are compared, computed and written as `classic` compiles them: two numbers by their value, two texts by their
  characters, a text and a number not at all, and an error in a condition makes the result unbound, as in SPARQL.
  `tests/test_sparql_ladder_semantics.py` runs every query of `tests/test_sparql_semantics.py` through both methods.
- Several SPARQL constraints of one shape share one alert. With `ladder` it is raised if any of them is violated;
  with `classic` they overwrite each other.

### Coverage

Every build writes `output/sparql-coverage.json`: how many of the SPARQL queries (`sh:select`, `sh:construct`) and
of the shapes with SPARQL the ladder compiles, and each shape that falls back with its reasons. A build with
`ladder` prints it:

```
SPARQL_ENGINE=ladder: 14 of 17 queries (82 %), 14 of 17 shapes
SPARQL_ENGINE=ladder: the shape https://industryfusion.github.io/contexts/example/v0/e2e_shacl/E2EQueryListShape runs on classic, the ladder does not support the predicate attribute
```

A shape without an IRI (a blank node) is named after its target class and what its queries say,
`_:<class>-<hash>`, the same in every build. A build in which `classic` did not compile every query of a shape that
falls back stops and names the shape.

The deploy (`make flink-deploy`, so also the KMS deployer's Job log) prints the shapes that run on `classic` again,
also for a prepared build. `make ladder-coverage` writes the coverage of the semantics suite and of the e2e KMS as
Markdown; the `Build` workflow shows it in its summary.

The goal is 100 % of the queries; the target of release 1.0 is about 80 %, counted in queries. Today the ladder
compiles 135 of 167 queries (80 %) of the semantics suite (`tests/test_sparql_ladder_semantics.py`, every query
`classic` supports) and 14 of 17 queries (82 %) of the e2e KMS.

The end-to-end test runs in a shard of its own, `flink-ladder`, when a pull request changes the files of the ladder,
and in every nightly run: `SPARQL_ENGINE=ladder make test-flink-e2e` deploys the whole `tests/e2e-kms`, whose
shapes the ladder refuses run on `classic`, and the suites expect the same alerts as with `classic`.

How it works is described in `lib/sparql_ladder.py` and `lib/sparql_ladder_sql.py`. For SQLite its functions are
registered with `sparql_ladder.register_sqlite`, so `make test-sqlite` cannot run it; `tests/test_sparql_ladder_parity.py`
compares both methods. The build writes the number of the ladder's joins into `output/sparql-ladder-joins.txt`;
`tests/bats/test-shacl-flink-ladder`, which `make test-flink-e2e` runs right after its deploy, compares it with the
running job's plan (`sparql_ladder_joins.py <plan.json>` counts them there) and checks that the deployed SQL is the
one of `SPARQL_ENGINE`. More means the planner copies levels (see `Functions.Barrier`), which doubles the joins with every
level: the check runs on every Flink the `flink-ladder` shard and the nightly run on.

### The time horizon of aggregates

A query with `GROUP BY` reads the attributes it aggregates with their history (every version). Before its joins, each
attribute instance (`id`) is cut to a window: the versions whose time is newer than the instance's newest time minus the
horizon, at most the newest `flink.aggregateVersions` of them (the cap, below). The time of a version is its
`observedAt`, else its write time `ts`. The anchor is the instance's newest version, not the wall clock: an instance
without new versions keeps its window. The aggregates stay the standard ones (`COUNT`, `SUM`, ...): when a version leaves
the window, Flink retracts it and the aggregate counts it out.

```turtle
iff:WorkpiecesOfTheLastHourShape a sh:NodeShape ;
    sh:targetClass iff:cutter ;
    sh:rule [ a sh:SPARQLRule ;
        ifa:horizon "PT1H"^^xsd:duration ;    # ifa: <https://industry-fusion.com/aggregators/v0.9/>
        sh:construct """ ... GROUP BY $this """ ] .
```

`ifa:horizon` on the rule node wins over one on the node shape, which wins over the default: `flink.aggregateHorizon` of
`helm/common.yaml` (`PT24H`), or `make build AGGREGATE_HORIZON=PT6H`.

**One window per (attribute, horizon).** A rule reads the window of its own horizon. Two rules over one attribute with
different horizons (in `tests/sql-tests/kms-rules/test8`, a `SUM` over `availabilityState` with the default `PT24H` and
a `COUNT` with its shape's `PT2H`) each get their own window and count different versions. Rules with the same horizon
over one attribute get the same window SQL, which Flink plans once and every reader shares. Flink cuts with a top-N
`ROW_NUMBER` per attribute instance (the newest versions, of equal times the later Kafka offset), joined with the
instance's newest time (`MAX`); SQLite keeps the same versions with window functions. Nothing of it is correlated
(no `UNNEST`), so the ladder, which reads its history facts in several places, gets one copy of each window and of
the joins above it. The ladder tags each history pattern with its horizon (`PH7200000`) and reads one window per
horizon. Every form of a pattern reads its window: a relationship read from its object, the first pattern of a group in
an `OPTIONAL`, and a variable predicate (`$this ?attribute [ ngsild:hasValue ?v ]`, classic only), which reads the
window of every attribute: each instance is cut alike (`tests/sql-tests/sql-cases/aggregate-horizon-shapes`).

**A version that a `FILTER` drops still anchors the window.** The window is cut before the query's joins and filters,
by the instance's newest version, whatever the query does with that version. In `tests/sql-tests/kms-rules/test4`
`model8.jsonld`, `urn:plasmacutter:1` has three `hasOutWorkpiece` versions, observed 2023-03-24 13:42 and 14:42, and
2100-03-24 15:42. The OEE rules count the workpieces observed between `startTime` (2000) and `endTime` (2099). The 2100
version is the newest, so the window (`PT24H`) keeps only it, and the `FILTER` then drops it: `urn:oee:1` gets no
`totalCount` and no `goodCount`, although two 2023 versions are inside the OEE interval. The same applies to a deleted
attribute version (`deleted=true`): it anchors, but counts nowhere. So after an attribute is deleted, its earlier
versions within the horizon still count: an aggregate over history counts what was observed, unlike the other checks,
which read only the live rows of the attributes view.

**The cap.** `flink.aggregateVersions` defaults to `auto`: `table.exec.mini-batch.size / 10` of the job, rounded down,
at least 1. With the generator's mini-batch size of 1000 (`lib/configs.py`, `MINI_BATCH_SIZE`, which the statementset is
written with) that is 100. The reason: a new version moves the anchor and re-emits the whole window of its instance,
as a retraction of its rows with the old anchor and an insertion with the new one, so about 2 x cap rows per window,
which its readers share. They must fit into one
mini-batch, so the retract/insert pairs of the unchanged versions cancel before the joins and the aggregate; with a cap
near the mini-batch size they fall into different batches and every row flows through. An explicit integer overrides it:
`flink.aggregateVersions` in `helm/common.yaml`, `--aggregate-versions`, or `make build AGGREGATE_VERSIONS=...`. The
build warns with the effective cap and the knob once a window is written. See `lib/horizon.py`.

**The cap shortens the horizon of fast attributes.** A window holds at most the newest `cap` versions, so the horizon
holds fully only for an attribute that changes at most once per `horizon / cap`: with the default cap of 100, once per
14.4 min for `PT24H` and once per 1.2 min for `PT2H`. An attribute that changes faster counts only its newest `cap`
versions, a shorter span than its horizon. The build names this interval for every horizon it writes a window for.
If such an attribute needs its full horizon, raise the cap: each update then re-emits more rows, and above a tenth of
the mini-batch size the unchanged ones no longer cancel within one batch.

**The state is bounded by the cap, not by the horizon.** The horizon decides which versions a window emits; the state
keeps the newest `cap` versions of every attribute instance whatever their age: the top-N, and the join with the anchor
holds them once more. A window therefore keeps about `instances x cap x 2` rows, where `instances` counts the attribute
instances of its attribute, and every further (attribute, horizon) pair keeps its own. A slowly changing attribute fills
its window up to the cap as well: with one version per hour and `PT2H`, 2 versions count and up to 100 stay in the
state. To size it, multiply the attribute instances read by aggregates with `2 x cap` per window: 10,000 instances and
the default cap keep about 2 million rows. If that is too much, lower `flink.aggregateVersions` (it holds for every
window); as long as `horizon / cap` stays at most the time between two changes of an attribute, the horizon still holds
fully (the build's warning names the interval). Bounding the state by the horizon itself needs an operator that drops a
version once it is older than the horizon and retracts it; plain SQL has none, and an aggregate into an array with an
`UNNEST` gives every reader its own copy of the window, which the ladder can't share.

## Test locally with SQLite

```bash
make test-sqlite
```

## Let Flink plan the validation

SQLite accepts SQL that Flink can't plan, such as a reserved word as an alias or a subquery Flink can't decorrelate.
On the platform such a statement fails only when the validation is deployed, as `DEPLOYMENT_FAILURE`, without the
planner's message. `make test-flink-plan` (in the Build workflow's job `flink-plan`) lets Flink plan every validation
statement of `tests/e2e-kms` first:
- with both SPARQL engines (with the ladder, the shapes it does not support run on classic);
- with the settings of the helm environments `default` (RocksDB) and `highthroughput` (HashMap).

It renders the releases with helmfile, as the deploy does. The operator's code (`FlinkSqlServicesOperator/tables_and_views.py`)
turns the tables and views into DDL (`tests/flink_plan/plan_sql.py`). Then Flink's `sql-client.sh` runs every
statement as `EXPLAIN`, embedded in the image of the stage `plan` of `FlinkSqlGateway/Dockerfile`
(`tests/flink_plan/run_plan.py`). A statement Flink can't plan fails the check, which names the statement and prints
the planner's message. A `state.backend` Flink does not know fails it too, since `EXPLAIN` takes any name there.

```bash
make flink-plan-image   # once, and after a change of FlinkSqlGateway/Dockerfile
make test-flink-plan    # FLINK_PLAN_HELMFILE=<path> for a helmfile other than the one on the PATH
```

The platform installs with helmfile 0.149; newer helmfile releases refuse the repository's helmfiles.

# Deploy Flink Jobs

## Deploy SHACL rules to Flink

```bash
make flink-deploy
```

`make flink-deploy` deploys a package fresh or over a running validation, and
decides how by a fingerprint of what it would deploy: the shacl release as
helmfile renders it with the deploy's values, and the constraint and knowledge
tables (`deploy_validation.sh`, specification
`shacl2flink/validation-deployment`). The fingerprint of a completed deploy is
kept in the ConfigMap `shacl-validation-fingerprint`, with the ID of its job.

- **The same package over the running validation** writes no table and keeps
  the job: written under a running job, the tables would reach it a second
  time through change data capture, and every count would double. The deploy
  only restarts Kafka Connect, so that Debezium publishes every existing entity
  again, once the job reads (below).
- **Anything else** -- another package, a change of the compiler or of a
  rendered value, no kept fingerprint, or no job running with all its tasks --
  replaces the validation through `make shacl-resync REPLACE=package` (below):
  the job is stopped and its topics are emptied, the SHACL alerts are closed
  and Core Services is reset, then `make deploy-install` writes the tables and
  installs the release (`helmfile sync`), the new job starts and a re-snapshot
  raises what is violated now. The fingerprint is kept only after all of that
  has completed, so an interrupted or failed deploy is replaced again by the
  next one. `make flink-undeploy`, `make flink-deploy` and `make shacl-resync`
  by hand are no longer needed after a package change.

A deploy therefore needs what the resync needs: Alerta, Core Services and the
platform watchdog (its ConfigMap `platform-watchdog-state`), also for the
first deployment. Without them it fails before it stops anything.

The validation's state backend is picked when the shacl chart is rendered:
RocksDB by default, HashMap with the opt-in high-throughput profile
(`HELMFILE_ENVIRONMENT=highthroughput`, for the platform and for
`make flink-deploy` alike). See "High-throughput profile" in
[helm/README.md](../../helm/README.md), with the heap sizing rule and when not
to use it. `make test-flink-throughput-e2e` tests it on a platform installed
with that profile.

Rules that aggregate over the attribute history (the versions of an attribute,
rather than its live value) and, with `SPARQL_ENGINE=ladder`, the ladder over the
history that runs every SPARQL query with an aggregate keep their state bounded
without a state TTL, on both backends, RocksDB and HashMap: each attribute
instance's history is cut to its time horizon (`ifa:horizon`, default `PT24H`)
and to at most the newest `flink.aggregateVersions` versions (the cap) before the
joins. The state is bounded by the cap: about two rows per version and attribute
instance of each window. See [The time horizon of aggregates](#the-time-horizon-of-aggregates).

Kafka Connect is restarted only once the deployed job reads entities and
attributes, which the job reads from the latest offset: after the operator has
taken over the statementset, its job runs with all its tasks and its readers of
the entities and attributes hold their partitions (`make restart-connect`,
`restart_connect.sh`; in a replacement, the resync's re-snapshot). If that is
not reached within `VALIDATION_START_TIMEOUT` seconds (1800), the restart fails,
says what is missing and leaves Kafka Connect alone: the existing entities are
then not validated until `make restart-connect` succeeds or the next
re-snapshot. With a state TTL, the `kafka-connect-restart` CronJob re-snapshots
every half TTL. Without one it restarts Kafka Connect only when the validation
job emptied its state (its start, a failover or a JobManager restart, each
without a checkpoint) more than 60 s after the newest Connect pod was created
and runs with all its tasks, or when a connector of the validation is FAILED or
UNASSIGNED.

### The knowledge topic `iff.rdf`

`iff.rdf` carries the knowledge table to the validation job. The kafka chart
declares it (`helm/charts/kafka/templates/rdf-topic.yaml`), next to the
rdf-table-connector that writes it; the generated shacl chart has no topic
for it. Its records are keyed by the table's primary key (subject, predicate,
index), and the topic is compacted, so Kafka keeps the newest record of each
triple and drops the older copies that every re-snapshot writes. A job that
starts without state reads each live triple once.

Nothing is deleted by age: the job has no state TTL, so the knowledge is not
re-sent periodically, and a job starting later must still find it. The policy
is `compact,delete` with `retention.ms=-1` rather than `compact` alone,
because Kafka refuses DeleteRecords on a topic that is only compacted
(`POLICY_VIOLATION`), and a package replace (`make flink-deploy` of a changed
package) empties `iff.rdf` that way. The open segment rolls hourly
(`segment.ms`), since Kafka never compacts it, and a removed triple's
tombstone stays a day (`delete.retention.ms`) for a job that catches up.

**Upgrade.** Before this change no chart declared `iff.rdf`: the broker
created it on the first write with its defaults (delete, `log.retention.hours`
of the environment, 7-day segments). The next `helmfile sync` of the platform
installs the KafkaTopic with the kafka release, and the Strimzi topic operator
adopts the existing topic and changes its config in place, keeping the topic
and its records (`test-shacl-flink-resync.bats` tests this on a test topic).

## Resync the SHACL alerts

```bash
make shacl-resync                  # keep the running validation job, if it can
make shacl-resync REPLACE=fresh    # replace it with a fresh job
```

The running job can be kept only when its statementset sets a state TTL
(`table.exec.state.ttl`): Flink's aggregates and deduplications pass an
unchanged result on again only while state expiry is enabled. The generated
statementset sets none, so without a TTL the re-snapshot would bring no closed
alert of a constraint that is still violated back. On such a statementset
`make shacl-resync` says so and runs as `REPLACE=fresh`.

`REPLACE=package` replaces the validation by a new package: the steps of a
fresh job, with the install of the package (`RESYNC_INSTALL`) between the reset
of Core Services and the start. `make flink-deploy` runs it; after a failure,
run that deploy again, not a resync with a fresh job, which would start the
old statements on the new tables.

The leaf checks write only violations, so nothing closes an alert that was
raised and not retracted although its constraint is satisfied now: after a
redeploy, a restore, or alerts that drifted. `make shacl-resync` brings the
alerts of service `SHACL Validator` in Alerta in line with what the deployed
validation finds now, for every constraint type. It needs no KMS and works on
the deployed statementset `shacl-validation`; without one it stops at once and
says to deploy the validation first. It runs these steps in this order, each
only after the previous one completed, and reports the start and end of each:

1. mark the validation degraded: the platform watchdog's `ValidationConsistency`
   alert becomes a warning that a resync is in progress and the SHACL alerts are
   incomplete, naming the current step;
2. with `REPLACE=fresh` only: stop the validation job (the statementset is deleted
   and kept in `~/.local/state/shacl-resync` until the job runs again) and delete
   every record of `constraint_table`, `constraint_combination_table` and
   `constraint_trigger_table`, so the new job replays nothing. No topic, and no
   record of another topic, is deleted;
3. close every SHACL alert that is not closed, whatever its status, and no other
   alert; after a stop only once no SHACL alert arrived for a settle time;
4. delete every record of `iff.alerts.bulk`, which Core Services would read again
   when it starts, and reset Core Services by its restart nonce, so it forwards
   raises with an unchanged severity and text again;
5. with `REPLACE=fresh` only: create the statementset again and wait for its job;
6. trigger a complete Debezium re-snapshot by deleting the Connect pods, and wait
   until every connector completed a snapshot that started after the resync began.
   The `kafka-connect-restart` CronJob keeps running;
7. wait until the re-snapshot is processed: the debezium-bridge, the validation
   job and Core Services have read every topic they consume to its end for a
   quiet period, and then a marker the command writes to `iff.alerts` (an alert
   of resource `shacl-validation`, event `ResyncMarker`, service `System`,
   severity `normal`, so it arrives closed) has reached Alerta through the
   alerta-bridge. The resync refuses to start when `iff.alerts` has more than one
   partition, since one marker covers one partition only;
8. end the degraded state and start one run of the platform watchdog, whose own
   judgement then sets `ValidationConsistency` again.

A resync without a replacement doesn't end an inconsistency the watchdog
reports, since the job keeps its state; `REPLACE=fresh` does. `REPLACE=checkpoint
RESTORE_FROM=<path>`, a restore of the job from a checkpoint or savepoint, is
refused before the first step until the statementset can be started from one
(#1042): the statementset has no field for it, the validation takes no retained
checkpoints, and the operator's savepoint path is passed in a form the submit job
doesn't read.

A failed or timed-out step stops the resync with the step's name and leaves
`ValidationConsistency` critical, naming the step, until a later resync
completes; if the job was stopped and not started again, the message says that
the validation doesn't run. Every step is safe to run again: run the command
again once the cause is removed. The time limits, the settle time
(`RESYNC_SETTLE`, 30 s) and the quiet period (`RESYNC_QUIET`, 30 s) are set by
environment variables, listed at the top of `shacl_resync.sh`. The quiet period
has to be longer than Core Services lets an alert wait (10 s, see "Timing of
Alerts" in `helm/README.md`); a shorter one is refused before the first step. It needs curl 7.55
or later, which reads Alerta's key from a file of mode 0600 instead of the command
line. Ctrl-C or a TERM ends the running step at once and counts as a failure of it. The command needs
an operator's rights: it patches the watchdog's ConfigMap and the Core Services
FlinkSessionJob, with `REPLACE=fresh` deletes and creates the statementset,
deletes the Connect pods, runs the Kafka tools in the broker pod and starts a
Job from the watchdog's CronJob.

What an operator loses: every SHACL alert is closed, and an alert that is still
violated is opened again within a minute, its history showing the resync. Its
acknowledgement and the time it was first opened are lost, and an alert that was
shelved before comes back shelved. The restart of Core Services sends the
attributes still in `iff.ngsild.attributes` to Scorpio again, as every Core
Services restart does. With `REPLACE=fresh` the validation doesn't run between
the stop and the start.

## Undeploy SHACL rules to Flink

```bash
make flink-undeploy
```

# References

[RDF] RDF
[RDFS] RDFS
[TURTLE] TURTLE
[OWL] OWL
[SHACL] SHACL
[JSONLD] JSON-LD
[XSD] XSD
[SPARQL]

## SPARQL expressions

`make check-queries KMS=<package>` says, without a build, which `sh:select` and `sh:construct` of a package cannot be
compiled, and why: the shape, the file and line, the pattern and the query. It also names every constraint and rule
that would be left out, because of its shape's target for example. A build says the same for all of them at
once before it stops. `check_queries.py --draft` checks one expression given as JSON, `--json` answers as JSON.
Which forms compile is in [docs/supported-features.md](docs/supported-features.md#sparql-based-constraints).
