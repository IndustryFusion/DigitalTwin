# Proposal

Issue: #1440

## Why

`SPARQL_ENGINE=ladder` (alpha) refuses a `FILTER` inside `OPTIONAL` ("a FILTER inside OPTIONAL"), which `classic` compiles. Since #1401 such a shape runs on `classic`, and five queries of the semantics suite count against the ladder's coverage:
- `optional with a filter`;
- `optional three`;
- `optional in optional`;
- `read again after an optional`;
- `read again after an optional first`.

With #1423 and the casts of #1439, these five bring the suite to 129 of 161 queries (80 %), the release target of 1.0 (#1399, plan B for the feature freeze 2026-12-28).

## What Changes

- **A condition on the optional join.** `OPTIONAL { P FILTER(e) }` is the left join of the group with `P` on the condition `e`, which may read both sides. The ladder evaluates `e` for every pair of a left row and a right row of the level's join. A left row with no right row for which `e` holds is kept with the optional variables unbound. An error in `e` counts as false, as in SPARQL.
- **One more function, two evaluators.** The level's existing `LEFT JOIN` gets the condition as one more term of its `ON` clause, through a new function of the ladder. The function exists in Python (SQLite, tests) and in Java (`FlinkSqlGateway/sparql-udf`, Flink), with shared vectors (#1396's rule). A query without such a condition passes it unconditionally.
- The five queries leave the semantics suite's list of refusals, and the README's list and figures follow.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-compilation`: new requirement "The ladder compiles a FILTER inside OPTIONAL".

## Impact

- Components: `semantic-model/shacl2flink` (`lib/sparql_ladder.py`, `lib/sparql_ladder_sql.py`, the tests, `README.md`) and `FlinkSqlGateway/sparql-udf` (a new function, its registration and vectors). Every deployment that uses the ladder needs a gateway image with the new function: a ladder build from after this change does not run on an older gateway.
- The ladder's join count does not change: the condition rides on the existing join of the level. The Flink plan check (`flink-plan`) proves Flink plans the non-equi `ON` term.
- No contract between components changes.

## Out of Scope

- `FILTER EXISTS` (the semi join, G8), property paths (G10), a variable predicate (#1182).
- `BIND` inside `OPTIONAL` over variables of the outer group (G11).
