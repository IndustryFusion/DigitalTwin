# Design

## Context

`lib/shacl_properties_to_sql.py` writes two statements that judge attribute values against node shapes: one for properties and one for relationships, each with a node-focus variant for shapes across relationships. Both statements start from the same join chain, the CTE `A1`: the live entity, the constraint rows of its type, the attribute at the constraint's depth (1 to 3, through `attributes_view`) and the class lookup in the knowledge. Every constraint kind is one `UNION ALL` branch that reads `A1`, filters it with its own condition, and writes its event and text; the count kinds group by the instance and test `minCount`/`maxCount` in a `HAVING`.

Flink inlines a CTE where it is read. Its plan then holds one copy of `A1` per kind: the kms example plans 123 joins, the e2e KMS 186. Every copy keeps its own join state and reads every attribute change.

Since #1258 the job runs mini-batch with one-phase aggregation, live-only views and no state TTL; since #1264 aggregating SPARQL rules read a history window. Neither touches `A1`.

The implementation this design describes was built and tested before the proposal: unit tests of both forms, the SQL tests, a planner check of the e2e and the example packages in Flink 1.20.4, a Flink comparison of both forms over a scenario of violations, fixes, deletes and re-creations, and throughput measurements on synthetic packages.

## Goals / Non-Goals

**Goals:**
- Each statement reads its chain once for all constraint kinds.
- The same alerts as one branch per kind, in Flink and in the SQLite checks.
- A switch back to one branch per kind, without a code change.

**Non-Goals:**
- Sharing SPARQL rules and constraints.
- Keeping a running job's state across the switch.

## Decisions

### D1: A correlated fan-out over one read of the chain

The statement reads `A1` once into a CTE `V`. Each row is fanned out by `CROSS JOIN UNNEST(ARRAY[CASE WHEN <condition of kind k> THEN k ELSE CAST(NULL AS INTEGER) END, …]) AS K(kind)`, keeping the non-null kinds: one output row per kind whose condition the row meets. The array is built from the row's own columns, so Flink plans a `Correlate`, which is stateless and keeps the parallelism of its input. One `GROUP BY` over the instance, the kind and the constraint columns then writes every kind: the count kinds aggregate their counted column as before, the other kinds pass their row through (`MAX` of the text). The `HAVING` is `kind <> 0 OR <the count's own HAVING>`.

The SQLite form reads a constant table of kinds and puts the conditions in a `CASE` of the join, which gives the same rows.

Alternatives considered:
- *A constant array (`UNNEST(ARRAY[1, 2, …])`):* Flink plans it as a cross join with the constant values, through a single-parallelism exchange, which serialises the job.
- *One branch per kind as today, with the chain as a view:* a view is expanded per reference like the CTE; the copies remain.
- *Subplan reuse by digest:* the branches differ in their filters, so their plans never share a digest above `A1`, and Flink does not reuse a join below a differing filter.

### D2: The kind templates name their parts; no SQL is parsed

Each kind's Jinja template names its event, its text and its condition (`{% set event %}…`, `{% set text %}…`, `{% set where %}…`); the count templates also name the counted expression. The branch form renders them in place, unchanged. The shared form reads the same parts from the template's module (`Template(…).make_module(params)`) and assembles `V` and the `GROUP BY` (`lib/shared_joins.py`). Both forms come from one list of kinds per statement (template, parameters, whether it counts).

Alternatives considered:
- *Extract the parts from the rendered branches with patterns:* a prototype did; it breaks with any change of a template's text.
- *A second set of templates for the shared form:* two copies of every condition and text to keep in step.

### D3: On by default, with a switch back

The shared form is the default. `--no-shared-joins`, `SHACL2FLINK_SHARED_JOINS=0` and `make … SHARED_JOINS=0` write one branch per kind. The flag wins over the environment. The two forms give the same alerts (D4), so the switch is for diagnosis and as a way back, not a choice of behaviour. The job's topology differs between the forms, so switching needs a fresh start of the validation job, with the re-snapshot every fresh start does.

Alternatives considered:
- *Opt-in, the old form as the default:* the measured gain (D5) would reach no deployment by default, and the default would be the form with more state and more joins.
- *No switch:* nothing to compare with when a result looks wrong.

### D4: The same alerts, also on retractions

Nothing upstream of `V` changes. The fan-out and the projection are deterministic per row, so a row of `A1` withdrawn by a retraction (a deleted attribute or entity through the live-only views) withdraws the same rows from the same groups. Mini-batch with one-phase aggregation folds the shared aggregate as it folded the count branches. `edeleted` stays an aggregate in the `HAVING`, never a grouping key. No state TTL is added: the job keeps none, so no accumulator expires.

The final alerts are the same. The intermediate records can differ: a kind that passes through the aggregate emits an update (`-U`/`+U`) where its branch emitted a replacement. In the Flink comparison the shared job emitted 1.7 % more trigger records during the change phases; the final state of the trigger topic and of the alerts was identical after every phase.

### D5: The effect

Measured with Flink 1.20.4 on the public packages (planner) and on synthetic packages (a local cluster with two CPUs, fan-out of ten entities per constraint, the RocksDB default of #1258 and the high-throughput profile's HashMap):

| | one branch per kind | shared |
|---|---|---|
| joins, kms example | 123 | 65 |
| joins, e2e KMS | 186 | 70 |
| records the joins read per attribute change, 20,000 constraints | about 199 | about 53 |
| RocksDB, 20,000 constraints, sustained msg/s | 294 | 1,188 |
| RocksDB, 100,000 constraints, sustained msg/s | about 125 | about 450 |
| HashMap, 20,000 constraints, sustained msg/s | 1,018 | about 2,780 |
| HashMap, 100,000 constraints | out of heap during the snapshot | keeps up with 1,200 msg/s |

Checkpoints are about 40 % smaller. The join state shrinks by 2.3 to 3.5 times; the state of the shared aggregate grows, since the non-count kinds now pass through it.

## Risks / Trade-offs

- **[Larger aggregate state]** → measured; the join state shrinks more than the aggregate grows, and checkpoints get smaller overall.
- **[A deploy replaces the running job]** → as for any change of the SQL; the fresh start re-snapshots. The README names it for the switch.
- **[More intermediate records]** → the final state is the same; consumers already see the trigger topic as an upsert stream.
- **[A future kind]** → it joins the list of kinds with its named parts; the unit test that compares both forms covers every kind in the list.
