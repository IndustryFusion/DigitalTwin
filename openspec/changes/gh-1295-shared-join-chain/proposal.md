# Proposal

Issue: #1295

Refs #1295

## Why

The property checks and the relationship checks of the validation job each define one join chain, the CTE `A1`: the entity, its constraint rows, the attribute at the constraint's depth (1 to 3) and the class lookup. Every constraint kind is a `UNION ALL` branch over `A1`: count, class, node kind, datatype, `sh:in`, `sh:pattern`, the bounds, the lengths, `sh:hasValue`. Flink inlines a CTE into every place that reads it, so the job runs one copy of the chain per kind, keeps the join state of every copy, and reads every attribute change once per copy.

The plan shows it on the public packages: 123 joins for the kms example, 186 for the e2e KMS (`tests/e2e-kms`); 54 of the property statement's joins hang off `attributes`. On synthetic packages with 20,000 and 100,000 constraints these copies dominate the CPU cost per record. With the RocksDB default (#1258), the job keeps up with a few hundred attribute changes per second at most.

## What Changes

- **One read of the chain, fanned out by kind.** The property statement, the relationship statement and their node-focus variants read `A1` once. Each row is fanned out into the kinds whose condition it meets, through a correlated `UNNEST` of an array built from the row (a stateless operator). One `GROUP BY` evaluates the count kinds and passes the other kinds through. The alerts are the same as with one branch per kind: the same keys, events, severities and texts.
- **On by default, with a way back.** `create_sql_checks_from_shacl.py --no-shared-joins`, `SHACL2FLINK_SHARED_JOINS=0` or `make build SHARED_JOINS=0` (also `make flink-deploy SHARED_JOINS=0`) generate one branch per kind, as before. `--shared-joins` and `SHACL2FLINK_SHARED_JOINS=1` state the default explicitly.
- **The kind templates name their parts.** Each kind's template names its event, its text and its condition, which both forms render. Nothing is parsed out of rendered SQL. The two forms come from one list of kinds per statement.
- **The SQLite checks** run the same fan-out with a table of kinds, so the SQL tests stay the oracle of both forms.
- **Unchanged:** the views, the tables, the settings of the statementset, SPARQL rules and constraints, and the inverse count (one kind, nothing to share). No state TTL hint is added.
- **Switching** either way changes the job's topology, so it needs a fresh start of the validation job (`make flink-undeploy`, `make flink-deploy`, which re-snapshots the knowledge and the entities). The README says so.
- **Tests:** unit tests that compare both forms on SQLite over all kinds; the switch; the SQL tests on the new default; an end-to-end check of the running job's plan; the existing Flink end-to-end suites on the new default.

## Capabilities

### New Capabilities

- `shacl2flink/shared-join-chain`: how the property and the relationship checks read their join chain: once for all constraint kinds by default, the same alerts as one branch per kind, the switch back, the oracle, the plan.

### Modified Capabilities

None. `shacl2flink/validation-state` keeps its requirements: no state TTL, mini-batch with one-phase aggregation, live-only views.

## Out of Scope

- Sharing the SPARQL rules and constraints, and the inverse count.
- A migration that keeps a running job's state across the switch; a fresh start with a re-snapshot is the recovery model.
- Fewer intermediate records on the trigger topic. The final state is the same; the aggregate may emit an update where a branch replaced a row.

## Impact

- **shacl2flink:** `lib/shacl_properties_to_sql.py` (the kind templates and the lists of kinds), `lib/shared_joins.py` (new), `create_sql_checks_from_shacl.py`, the `Makefile` variable `SHARED_JOINS`, the README, the tests.
- **helm, FlinkSqlGateway, the views:** none.
- **Deployments:** the generated SQL of every package changes. A deploy after this change replaces a running validation job, which is a fresh start with a re-snapshot as for any change of the SQL.
- **Results:** the same alerts.
- **Contracts between components:** none change. Topics, keys and the alert format keep their form.
