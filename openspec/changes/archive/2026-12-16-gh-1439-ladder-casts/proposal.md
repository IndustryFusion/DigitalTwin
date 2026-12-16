# Proposal

Issue: #1439

## Why

`SPARQL_ENGINE=ladder` (alpha) refuses the casts `xsd:double(...)` and `xsd:decimal(...)`, which `classic` compiles to `CAST(... AS DOUBLE)`. Since #1401 such a shape runs on `classic`, and three queries of the semantics suite count against the ladder's coverage:
- `cast`;
- `cast against a variable`;
- `decimal cast`.

They are part of plan B for the 1.0 feature freeze (#1399): with #1423 and #1440, the suite reaches 129 of 161 queries (80 %).

## What Changes

- **Two casts, one value kind.** On the ladder, `xsd:double(x)` and `xsd:decimal(x)` give the number of `x`, as `classic`'s `CAST(x AS DOUBLE)` does. A number and a text that reads as a number cast. Anything else is unbound.
- **Written by value.** A cast result that is written, with `STR` or as a constructed value, follows the rule Marcel decided for #1209: by its value, a whole number without a fraction (`10`), any other value as a plain decimal (`9.5`). This is how the ladder already writes computed numbers.
- **Both evaluators.** The operator exists in Python (`lib/sparql_ladder.py`) and in Java (`FlinkSqlGateway/sparql-udf`), with shared vectors (#1396's rule).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-compilation`: new requirement "The ladder compiles the casts to xsd:double and xsd:decimal".

## Impact

- Components: `semantic-model/shacl2flink` (`lib/sparql_ladder.py`, the semantics tests, `README.md`) and `FlinkSqlGateway/sparql-udf` (an operator of the expression evaluator, vectors). A ladder build that uses a cast needs a gateway image of this release.
- No contract between components changes, and no SQL statement changes: the cast is part of the rows' expressions.

## Out of Scope

- Other datatypes as functions (`xsd:int`, `xsd:long`, `xsd:boolean`, ...): neither method compiles them today.
- How `classic` writes computed numbers. #1209 changes that, with the rule this change follows.
