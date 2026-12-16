# Design

## Context

`lib/sparql_ladder.py` maps cast functions to operators of its expression language (`CASTS`: `integer`, `float`, `string`, `dateTime`). `evaluate` computes them in Python, and `Expression.java` computes them in Flink. `tests/sparql-ladder-vectors.json` holds the shared answers. A computed number is written by `number_term` / `numberTerm`: by its value, a whole number without a fraction. Marcel decided on 2026-12-14 that this is the rule for both methods (#1209).

`classic` compiles `xsd:double` and `xsd:decimal` alike, to `CAST(x AS DOUBLE)` (`lib/sparql_to_sql.py`).

Conflicts: the README lists "casts to `xsd:double` or `xsd:decimal`" among the forms the ladder does not support; that entry goes.

## Decisions

### D1. One operator `double` for both casts

`CASTS` maps `xsd:double` and `xsd:decimal` to a new operator `double`. Its value is the number of its argument (`number()`), and it is unbound for anything else. As a term it is written with `number_term`, the same as an arithmetic result. Java gets the same `case "double"` next to `"float"`.

Alternatives:
- Two operators. Rejected: `classic` makes no difference between them (both `DOUBLE`), so the ladder would have to make up one.
- Reuse `float`. Rejected: `float` writes with SPARQL's float form (`float_term`, `10.0`), which is not how `classic` writes a double.

### D2. Vectors

Shared vectors cover:
- a number and a numeric text (`"9.50"` → `9.5`, `"10"` → `10`);
- a text that is not a number (unbound);
- a comparison of a cast with a number;
- `STR` of a cast.

`test_every_operator_of_the_evaluator_has_a_vector` (#1396) then covers `double` as well.

## Risks / Trade-offs

- **Precision.** `DOUBLE` in both evaluators: the same IEEE value in Python and Java, so the same text from `number_term` / `numberTerm`. `xsd:decimal` loses exactness beyond double precision, exactly as `classic` does.
- **Gateway compatibility.** A ladder build with a cast needs a gateway that knows `double`. The README already states that a ladder build needs the gateway of its release.
