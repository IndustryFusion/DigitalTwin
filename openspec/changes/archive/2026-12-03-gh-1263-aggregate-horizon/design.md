# Design

## Context

shacl2flink compiles SPARQL rules (`sh:rule`) and constraints (`sh:sparql`) into Flink SQL, with two methods (`classic`, `ladder`), and into SQLite for the SQL tests, which serve as the oracle. A query without `GROUP BY` reads the live attributes (`attributes_view`). A query with `GROUP BY` reads the attributes it aggregates from the append-only `attributes` table, every version an attribute ever had; with `ladder` it runs in the history ladder, whose facts read the same table.

Since #1258 the job has no state TTL. Its joins and aggregates are bounded by the live model, except these history reads: their joins and aggregates keep every version, on RocksDB on disk and on HashMap in heap, and grow with the total traffic. #1258 named this as the remaining risk and left it to a separate change.

The implementation this design describes was built and tested before the proposal: unit tests of both engines, the SQL tests, and local Flink MiniCluster runs that compared every step with the SQLite oracle and measured the checkpoint size under sustained updates.

## Goals / Non-Goals

**Goals:**
- The state of aggregates over history stays flat under sustained attribute updates, in both methods.
- Flink and the SQLite checks give the same results, also with different horizons on one attribute, versions falling out and deletes.
- Queries without `GROUP BY` compile byte for byte as before.
- The horizon is set per rule, with a default, and its consequences are documented.

**Non-Goals:**
- Bounding the deduplication rows of the views.
- A per-attribute rate model; the build does not know how often an attribute changes.
- An operator that re-emits only the changed rows of a window.

## Decisions

### D1: Cut the history before the joins, keep the standard aggregates

Each history read of an aggregating query becomes a window per attribute instance (the attribute's `id`): the versions whose time is later than the instance's newest time minus the horizon, at most the newest N. In Flink the window is plain SQL, the same cut the SQLite oracle makes with window functions: a top-N `ROW_NUMBER` per `id` (the newest N versions; of equal times the later Kafka offset first) joined on `id` with `MAX` of the time per `id` (the anchor), keeping the versions after the anchor minus the horizon. When a newer version arrives, the Rank retracts the version it pushes out of the N, the anchor moves, the join retracts what fell behind the horizon, and the joins and the standard aggregate above (`COUNT`, `SUM`, …) count it out. The joins below the aggregate then hold one window per instance instead of the whole history. The Rank keeps N rows per instance, the `MAX` one, the join N + 1.

The window is put in place where the generator writes the attribute table, which knows the table's alias and the attribute's name, so every form of a pattern reads it: a relationship read from its object, which an earlier pattern binds, or the first table of a group of patterns in an `OPTIONAL`, as well as the plain `?entity <attribute> [ … ]`. A variable predicate (`$this ?attribute [ ngsild:hasValue ?v ]`) has no one name: it reads the window of every attribute, the same cut per instance, since an instance is of one attribute. The ladder refuses a variable predicate, so the two methods cannot disagree on it.

Nothing of the window is correlated, so all readers of one window SQL share one copy of it in the job (Flink's subplan reuse compares the plans' digests). This matters for the ladder, which reads its history facts at every level of the history ladder (D5).

Alternatives considered:
- *An aggregate function grouped by `id` that holds the window as an array, and `CROSS JOIN UNNEST` (the third prototype):* the same results, but `UNNEST` is a correlation, and each reference to it gets a correlation id of its own. Flink then copies everything above it once per reader: the ladder, which reads its history facts in several places, got one copy of its facts, of the alpha join and of the `UNNEST` per reader (the `flink-ladder` shard counted 11 ladder joins in the plan where the build had 9), and each copy re-emitted 2 × cap rows per update. A `CREATE TEMPORARY VIEW` of the window does not help: the view is expanded per reference, with new correlation ids. It also needs a function in the gateway image.

Alternatives considered:
- *Horizon-aware aggregate functions instead of `COUNT`, `SUM`, … (the first prototype):* they bound the aggregate's accumulator, but not the joins below it, which still receive and keep every version. Measured under sustained updates, the state kept growing linearly, at the same rate as without them; the aggregates were a small part of it. With the cut before the joins, the checkpoint size stopped growing in both methods once every instance held its cap of versions.
- *Both, the window and horizon aggregates:* the aggregates add nothing once their input is the window, and cost accumulators.

### D2: Anchored on the data, not on event time

The window is anchored on the instance's newest time, a high-water mark: nothing moves it back, as the history is append-only. No watermark, no timer, no wall clock: an instance without new versions keeps its window and its result.

Alternatives considered:
- *Event-time `OVER` windows or interval joins:* they expire rows only as the watermark advances. An attribute that stops changing would keep its last horizon forever unless a heartbeat advanced the watermark of every partition, and an idle source would stall it; #1258 removed idle sources and event-time attributes from the views for the same kind of stall. A heartbeat is new infrastructure and makes the results depend on processing time, so the SQLite oracle could not reproduce them.
- *Wall-clock anchor:* the results would depend on when the job runs, not on the data; not reproducible in the oracle.

### D3: No state TTL on the history joins

Alternatives considered:
- *A state TTL on the joins and aggregates over history:* expiry drops a row silently and sends no retraction, so the aggregate above keeps counting an expired version, and the result depends on processing time. It also brings back the expiry and re-snapshot machinery #1258 removed. The window retracts what leaves it, so the aggregate stays exact. `shacl2flink/validation-state` "No state TTL" stays true: the window is part of the SQL, not a state time-to-live.

### D4: The anchor is the attribute instance's newest version, not the group's

Each attribute instance anchors its own window by its own newest version, whatever the query does with that version.

Alternatives considered:
- *An anchor per group (the newest observation among the rows of the aggregate's group):* the group is known only after the joins, but the window must be cut before them (D1). A change on the live side, such as a moved interval in a `FILTER` or a deleted related entity, can make old versions part of the group again, so every version must stay in the joins: the state cannot be bounded. In the prototype, the group anchor also diverged from the oracle when the group's newest row was retracted: Flink kept the higher anchor, the oracle fell back, until the next newer observation.

Consequences, documented in the README:
- **A version a `FILTER` drops still anchors.** In `kms-rules/test4` `model8`, an attribute instance has two versions observed in 2023 and one observed in 2100. The OEE rules count the versions between 2000 and 2099. The 2100 version is the instance's newest, the default window keeps only it, and the `FILTER` drops it: the rule writes no `totalCount` and no `goodCount`, although two versions lie in the interval. The test's expectation changes accordingly.
- **A deleted version anchors** as well: it is a version of the instance. It counts nowhere, as before.
- **A late version** older than the horizon of the instance's newest version is not counted; one older than every version of a full window neither.

### D5: One window per (attribute, horizon)

A query reads the window of its own horizon. Queries with the same horizon over one attribute produce the same window SQL, which Flink plans once. The ladder tags each history pattern with its horizon and reads one window per horizon; its rules of one horizon share it, and so do all places of the ladder that read its history facts (D1). The join inside a window is no join of the ladder: the build does not count it in the ladder's joins, and neither does the plan check of the `flink-ladder` shard.

Alternatives considered:
- *One window per attribute, with the longest horizon of its readers (the second prototype):* cheaper, but a rule with a shorter horizon counted the longer one, since the aggregate no longer cuts (D1). A rule's result would depend on other rules of the package.
- *Refuse different horizons on one attribute at build time:* simple, but rules about the last hour and the last day of one attribute are an ordinary need.

### D6: The cap `auto` = mini-batch size / 10

A new version moves the anchor and re-emits the whole window of its instance: its rows joined with the old anchor as retractions and with the new one as insertions, about 2 × cap rows per window, which all its readers share. Mini-batch (`shacl2flink/validation-state`) folds a retraction and an insertion of the same row within one batch, so of an update only the changed rows reach the joins and the aggregate; that holds only while the 2 × cap rows fit into one mini-batch. `auto` is the job's mini-batch size divided by 10, rounded down, at least 1: 100 with the size of 1000. The size is one constant of the generator, from which both the statementset setting and `auto` derive, so they cannot drift.

Measured with one instance and a full window (with the third prototype's `UNNEST`, which re-emits the same rows as the join): at a cap of 10 and 100, about 2 × cap rows left each window reader per update and at most about 2 to 4 rows reached the joins above. At a cap of 1000, the 2 × cap rows of one update exceeded the mini-batch, the pairs fell into different batches, all of them flowed through the joins and the aggregate, and the job processed about one update every two seconds for that instance.

Alternatives considered:
- *A fixed default of 1000:* the cliff above.
- *Mini-batch size / 2, the largest cap that still fits:* leaves no room for other records in the same batch, which mini-batch shares with every other input.
- *No cap, the horizon alone:* a fast attribute fills its window without limit within the horizon, so the cost per update and the state are unbounded by the configuration.

### D7: `observedAt`, else the write time `ts`

The time of a version is its `observedAt`, else its write time `ts`, for its place in the window and for the anchor. The views order the same way (`shacl2flink/validation-state`, the event time). A version with neither falls out only by the cap, as the oldest; the Kafka source always gives `ts`, so only hand-written SQL reaches that case.

Alternatives considered:
- *`observedAt` only:* attributes written without `observedAt` would never fall out by time.
- *`ts` only:* a late or replayed observation would count by when it was written, not when it was observed.

### D8: The horizon of a rule and the default

`ifa:horizon` (namespace `https://industry-fusion.com/aggregators/v0.9/`, that of the custom aggregators) on the rule node wins over one on the node shape, which wins over the default. A SPARQL constraint has no rule node; it takes its node shape's horizon. Two values on one node stop the build, and so does an invalid value on the node of any rule or shape, whether its query aggregates or not. The value is a duration of weeks, days, hours, minutes and seconds, with decimal fractions, rounded to milliseconds; years and months have no fixed length and are refused, as are an empty duration and one of zero length.

The default is `flink.aggregateHorizon` of `helm/common.yaml`, `PT24H`, read when shacl2flink generates the job, as `kafkaBridge.hashlength` is; `--aggregate-horizon` and `make build AGGREGATE_HORIZON=…` override it. It is fixed in the generated SQL; a change needs a rebuild and redeploy.

Alternatives considered:
- *A helm value rendered into the statementset:* the horizon is a literal of each window's SQL and selects which windows are shared; a render-time value would need the generator's sharing decision at render time.
- *No default, a horizon required on every aggregating rule:* every existing package with an aggregate would stop building.
- *`ifa:horizon` on the `sh:sparql` node of a constraint:* not read; the constraint takes its node shape's. Out of scope.

### D9: The Kafka offset and the event time are not part of the window

The window carries every column of the `attributes` table except the Kafka offset and the computed event time. The offset is read by `attributes_view`'s order and by the window's Rank, as the last tie-break: of equal times the later arrival (one key, one partition, so the higher offset) is the newer version, as the SQLite oracle orders by its insertion order. No query reads it. The event time is computed from `observedAt` and `ts`, which the window carries. A unit test compares the window's columns with the sql-core chart's attributes table, so a new column must be added to the window or excluded on purpose.

Alternatives considered:
- *Carry the offset:* it would make two otherwise equal versions different rows, and the oracle has no such column.

### D10: A new capability

The requirements go into a new capability, `shacl2flink/aggregate-horizon`, not into `shacl2flink/validation-state`. The horizon is a part of the rule language a package author writes (`ifa:horizon`) and changes what an aggregating rule counts; it has its own settings, a build warning and its own oracle. `shacl2flink/validation-state` holds the job settings and views by which the job keeps and frees state, and stays as it is.

Alternatives considered:
- *Added requirements in `shacl2flink/validation-state`:* it would mix rule semantics into the job settings, and its purpose would have to change.

## Conflicts with existing specs and documentation

- `shacl2flink/sparql-compilation`, "The ladder job does not grow with the queries": the number of ladder joins and statements stays independent of the number of queries (the join inside a window is no ladder join). The ladder does gain one window per distinct (attribute, horizon) pair over history attributes, not per query.
- The shacl2flink README's section on the state without a TTL says the history aggregates grow without bound until a later change adds a time horizon. This change must update that paragraph.

## Risks / Trade-offs

- **The state of a window is bounded by the cap, not by the horizon.** The top-N keeps the newest cap versions of each instance and the join behind it keeps them too; the horizon only decides what the window emits. So a window holds about instances × cap rows twice, also when its horizon covers fewer versions, and each further (attribute, horizon) window repeats that. With the default cap of 100 this is small per instance; a long-lived model with many instances and a raised cap should size for it.

- **Each extra horizon on an attribute is a window of its own**, with its own Rank, anchor and join, and its own 2 × cap rows per update of the attribute. Its readers share it, in both methods.
- **The window keeps about twice the rows of an array** (the Rank's N, the join's N + 1), the price of a window without a correlation (D1).
- **The cap shortens the horizon of fast attributes.** A window holds at most the newest cap versions, so a horizon holds fully only for an attribute that changes at most once per horizon / cap: with cap 100 once per 14.4 min for `PT24H`, once per 1.2 min for `PT2H`. A faster attribute counts only its newest cap versions, silently. The build warns with this interval per horizon; the rate is unknown at build time, so it cannot refuse.
- **A `FILTER`-dropped newest version still anchors the window** (D4). A future or past observation outside a rule's interval can empty the window for that rule. Documented; a switch to filter before the window is out of scope.
- **Deleted versions anchor** (D4). A deletion of an attribute value moves the anchor to its time.
- **Custom aggregators are windowed too.** A query with `GROUP BY` over a custom aggregator such as `ifa:statetime` reads the window as well, so it sees at most the horizon and the cap of history. The SQL test of the custom aggregators keeps its expectation.
- **A full window costs 2 × cap rows per update** (D6). Raising the cap above a tenth of the mini-batch size loses the folding.
- **Results change for existing packages** with aggregates over a history longer than 24 h, or with more than 100 versions per instance within the horizon. A deploy replaces the job.
- **The state bound is measured, not asserted, in CI.** The Flink end-to-end test checks the results of an aggregating rule with a horizon, including a version falling out; that the checkpointed state stays flat was measured under a sustained load outside CI (tasks).
