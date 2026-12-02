# Proposal

Issue: #1263

Refs #1263

## Why

Since #1258 the validation job runs without a state TTL. Its state is bounded by the live model, with one exception: a SPARQL rule or constraint that aggregates with `GROUP BY` (`COUNT`, `COUNT(DISTINCT)`, `SUM`, …) reads the append-only `attributes` history, in the `classic` and the `ladder` method. Its joins and its aggregate keep every attribute version ever written, so on both state backends that state grows with the total traffic. The README and the design of #1258 name this as the remaining risk.

Bounding the aggregate alone is not enough: in a prototype that only replaced the aggregates with horizon-aware ones, the joins below the aggregate kept every version and the state grew as fast as before. The history has to be cut before the joins, and the SQLite checks must compute the same result as Flink.

## What Changes

- **A window before the joins.** Every history read of an aggregating query reads a window instead: for each attribute instance, the versions whose time is later than the instance's newest time minus the horizon, at most the newest N of them. The time of a version is its `observedAt`, else its write time `ts`. When a newer version pushes an older one out, Flink retracts it and the standard aggregate counts it out. The aggregates stay as they are.
- **The anchor is the instance's newest version**, never the group's and never the wall clock. A version that a `FILTER` of the query drops, or a deleted version, still anchors the window. The README documents this.
- **A horizon per rule, with a default.** `ifa:horizon "PT1H"^^xsd:duration` on the rule node, else on its node shape, else the default `flink.aggregateHorizon` of `helm/common.yaml` (`PT24H`), which `--aggregate-horizon` or `make build AGGREGATE_HORIZON=…` override. Durations of weeks, days, hours, minutes and seconds are accepted; years and months are refused. The default is fixed when the job is generated.
- **One window per (attribute, horizon).** Rules that read one attribute with different horizons count different versions; rules with the same horizon share one window. The ladder reads one window per horizon.
- **A version cap.** `flink.aggregateVersions` defaults to `auto`: the job's mini-batch size divided by 10, so 100. An integer, `--aggregate-versions` or `make build AGGREGATE_VERSIONS=…` override it. The build warns with the effective cap and with how far it shortens each horizon for an attribute that changes faster.
- **The SQLite checks** compute the same window, so the SQL tests stay the oracle of Flink.
- **Queries without `GROUP BY` compile unchanged.**
- **Tests:** unit tests of the horizon and of the Flink window SQL; the SQL test `kms-rules/test8` (three rules with three horizons, two of them over one attribute); the SQL case `sql-cases/aggregate-horizon` (deletes, versions without `observedAt`), whose runner now also compares the attributes the rules write; the expectation of `kms-rules/test4` `model8`, which changes because of the anchor.

## Capabilities

### New Capabilities

- `shacl2flink/aggregate-horizon`: the time horizon of aggregates over attribute history: the window, its anchor, the horizon of a rule and its default, the accepted durations, the version cap and its warning, the SQLite oracle, and the bounded state.

### Modified Capabilities

None. `shacl2flink/validation-state` keeps its requirements; its "No state TTL" stays true, as a window is no time-to-live (design, D1 and D3).

## Out of Scope

- Bounding the one deduplication row per key ever seen in the views.
- A switch that applies a query's `FILTER` before the window, so that a filtered version does not anchor.
- Excluding deleted versions from the anchor.
- An operator that emits only the changed rows of a window (+1 new, −k evicted) instead of the whole window; it needs process table functions of Flink 2.x or a DataStream operator.
- Following a mini-batch size set at render time; the size is a generator constant today.
- `ifa:horizon` on an `sh:sparql` node (design, D2).

## Impact

- **shacl2flink:** the generator (`lib/horizon.py`, new; `lib/sparql_to_sql.py`, `lib/shacl_construct_to_sql.py`, `lib/shacl_sparql_to_sql.py`, `lib/sparql_ladder.py`, `lib/sparql_ladder_sql.py`, `lib/utils.py`, `create_sql_checks_from_shacl.py`), the `Makefile` variables `AGGREGATE_HORIZON` and `AGGREGATE_VERSIONS`, the README, the SQL tests and their runner.
- **FlinkSqlGateway:** none; the window is plain Flink SQL (design, D1).
- **helm:** `helm/common.yaml` gains `flink.aggregateHorizon` and `flink.aggregateVersions`, read when the job is generated; no chart changes.
- **Results:** aggregating rules count only within their horizon. A package whose aggregates relied on the whole history counts less; `kms-rules/test4` `model8` loses two values (design, D4). A deploy after this change replaces a running validation with an aggregating rule, since its SQL changes.
- **Contracts between components:** none change. Topics, keys, the alert format and the attributes the rules write keep their form.
