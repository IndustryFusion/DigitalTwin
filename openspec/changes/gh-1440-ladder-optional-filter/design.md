# Design

## Context

A level of the ladder is one SQL join (`lib/sparql_ladder_sql.py`, `ladder_ctes`):

```sql
SELECT … sparql_step(<level>, l.path, l.b, r.b) AS T
FROM (left rows) AS l LEFT JOIN (right rows) AS r ON l.node = r.node AND l.k = r.k
```

`sparql_step` (Python `udf_step`, Java `Functions`) reads the rule's step from `path`, `[kind, condition, width, side, key, node]`. It drops the row when the kind is `inner` and nothing matched, or when `condition` does not hold. A `left` step's condition is applied after the join. That is right for the zero-length step of `rdfs:subClassOf*`, which uses it (#1144). For `OPTIONAL { … FILTER(e) }` it is wrong: a left row whose matches all fail `e` must be kept with the right side unbound, and dropping the failing pairs after the join loses it.

Conflicts: the README lists "a `FILTER` inside `OPTIONAL`" among the forms the ladder does not support; that entry goes.

## Decisions

### D1. The condition goes into the ON clause

The step of a left join gets a second condition, `on`, next to the existing post-join `condition`. The level's join becomes:

```sql
… LEFT JOIN (right rows) AS r ON l.node = r.node AND l.k = r.k AND sparql_match(<level>, l.path, l.b, r.b)
```

`sparql_match` is true when the step has no `on` condition, and otherwise evaluates it over the slots of both rows (left, then right). An error counts as false. Since it sits in `ON`, a left row whose right rows all fail it gets the NULL right side the SQL `LEFT JOIN` gives, and `sparql_step` keeps it as it keeps any left row without a match.

Alternatives:
- A second join per level for conditional optionals. Rejected: it doubles the joins (spec "The ladder job does not grow with the queries").
- Keep failing pairs and dedupe the left row later. Rejected: a left row with several right rows, some passing, must not also appear unbound; telling them apart needs a group by per level.

### D2. Two evaluators, shared vectors

`sparql_match` is a new function of the ladder: `udf_match` in `lib/sparql_ladder.py`, registered for SQLite by `register_sqlite`, and a `ScalarFunction` in `FlinkSqlGateway/sparql-udf`, declared non-deterministic like the other functions (see `Functions.Barrier`), so the planner does not copy levels. `tests/sparql-ladder-vectors.json` gets vectors for a holding, a failing and an erroring condition, a step without `on`, and a NULL right side. `VectorsTest.java` and the Python tests run them. `test_every_operator_of_the_evaluator_has_a_vector` stays the gate.

### D3. Where the FILTER goes

`Query.tree` builds `Join(left, right, 'left')` for a `LeftJoin` whose expression is not `TrueFilter`, and splits the expression into its conjuncts:
- A conjunct that reads only the optional side's variables is put on the right subtree (`add_condition`). Filtering the right rows before the left join keeps the same left rows, with or without a match, and it is cheaper.
- Every other conjunct goes into the join's `on` list, resolved against the join's layout.

The outer join is never filtered by it: the left rows stay whatever the condition says.

## Risks / Trade-offs

- **A non-equi term in a streaming LEFT JOIN.** Flink keeps both sides in state either way. The extra term changes which pairs match, not the state. The `flink-plan` job plans the e2e KMS with the term on every level; #1406 runs a ladder scenario in real Flink.
- **Gateway compatibility.** A ladder build calls `sparql_match`, so an older gateway image fails the deploy. The README says a ladder build needs the gateway of the same release, as it already does for the existing functions.
- **Cost.** One function call per matched pair on every level, for all rules. It returns at once for a step without `on`.
