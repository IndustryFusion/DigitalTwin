# Design

## Context

`create_sql_checks_from_shacl.py` compiles SPARQL either with `classic` (`lib/shacl_sparql_to_sql.py` for `sh:sparql`, `lib/shacl_construct_to_sql.py` for `sh:rule`, one statement per query) or with `ladder` (`lib/sparql_ladder.py` turns every query into rows of the `rdf` table, `lib/sparql_ladder_sql.py` writes the fixed statements that evaluate them). `constraint_rules` and `construct_rules` of the ladder raise on the first query they refuse, the build catches it and stops. The property constraints are compiled the same way with both methods.

Conflicts with existing specs and documentation:
- `shacl2flink/sparql-compilation`, "The ladder fails loud": removed by this change (delta spec).
- `semantic-model/shacl2flink/README.md`, "Compile SPARQL: classic or ladder": "Such a query stops the build and is named; there is no fallback", and the paragraph on `LADDER_REFUSED_E2E`. Both are rewritten.
- The parity inventory's G20: the constraints of one shape share one alert event, `SPARQLConstraintComponent(<shape>)`. The ladder groups them into one alert, `classic` lets their statements overwrite each other. A shape must therefore never be split between the methods.

## Decisions

### D1. The unit of the fallback is the shape

A shape with any refused SPARQL constraint or rule goes to `classic` as a whole: all its `sh:sparql` and all its `sh:rule`.

Alternatives:
- Per query. Rejected: two constraints of one shape on different methods would write the same (resource, event) from two statements, with neither method's semantics (G20).
- Per shape for constraints, per query for rules. Rules write attributes, not alerts, so a split would be safe for them. Rejected for now: one rule per shape is the norm in every package, it saves nothing measurable, and "the shape runs on classic" is the simpler thing to report and to read at deploy.

### D2. The ladder collects its refusals

`constraint_rules` and `construct_rules` return the rules they compiled and, for every refused query, the shape and the message they raise today (`failing_for`). `compile_rules` drops the rules of every shape with a refusal, also those it compiled, and returns the refused shapes with their messages. A shape refused for several reasons lists each.

`scoped` (a `BIND` of what its group does not bind) keeps raising `UnsupportedShape`: `classic` refuses the same form with the same check (`lib/sparql_scope.py`), so falling back cannot help, and the build stops as today.

A shape is named by its IRI. A blank node has another id in every parse, and a build parses the shapes several times: the ladder's constraints, its rules and the two classic translations each read another graph. Such a shape is named by what it says, `_:<target class>-<hash of its targets, queries and messages>`, which every parse gives alike. Two shapes that share the name say the same, so they are refused or compiled alike, and they count as one shape.

Alternatives:
- Pass one graph to all four readers. Rejected for now: each needs another closure of the knowledge, and the properties change theirs.
- Refuse a shape without an IRI. Rejected: `classic` compiles it.
- Catch the exception per query in the build and retry. Rejected: the ladder's rule names and rows are built in one pass, and the build would have to know the ladder's internals to restart it.

### D3. `classic` compiles the fallback shapes only

`translate_sparql` and `translate_construct` take an optional set of shapes; without it they compile every shape as today. The build passes the refused shapes. Their problems (`UnsupportedQueries`) join the other errors and stop the build with all of them listed, as `classic` does.

After the fallback the build compares, per refused shape, the queries `classic` compiled with the queries the ladder counted. Where they differ it stops and names the shape, so that no error in the matching can drop a query while the report says it runs on `classic`.

The statements, tables and views of both methods are merged as today: tables and views as a sorted union, the statement sets appended. Without a refused shape `classic` is not called, so the generated files are byte for byte those of today's ladder build (scenario "Asked for, nothing refused"). The rule names of the ladder (`S<n>`, `C<n>`) keep their numbering over all queries, so the rows of a shape do not change when another shape starts or stops falling back.

Alternatives:
- Run `classic` over everything and drop the shapes the ladder compiled. Rejected: twice the build time on large packages, and `classic` problems of shapes the ladder compiles would stop a build that needs nothing of `classic`.

### D4. The coverage report

Every build writes `output/sparql-coverage.json`:

```json
{"engine": "ladder",
 "queries": {"ladder": 11, "all": 15},
 "shapes": {"ladder": 8, "all": 12},
 "fallback": [{"shape": "<IRI>", "queries": 2, "reasons": ["the predicate a", "..."]}]}
```

and prints a summary to stderr: `SPARQL_ENGINE=ladder: 11 of 15 queries (73 %), 8 of 12 shapes`, then one line per fallback shape with its reasons. A query is one `sh:select` or one `sh:construct` of an active shape, counted as both methods find them: a SPARQL constraint whose own node says `sh:deactivated true` is compiled by both today (#1319), so it is counted until #1319 is fixed. With `classic` the file says `"engine": "classic"` and `ladder: 0`, so a deploy never reads a stale report of an earlier ladder build.

The release target counts queries, so the figures stay comparable with the 1.0 baseline of #1399 (111 of 154). Shapes are reported beside them because the fallback works per shape.

Alternatives:
- Only a log line. Rejected: the deploy of a prepared build and CI need to read it without the build's log.
- Count shapes only. Rejected: not comparable with the baseline, and one shape can hold many queries.

### D5. The deploy names the fallbacks

`deploy_validation.sh` prints the fallback lines of `output/sparql-coverage.json` before it deploys, when the engine is `ladder` and the list is not empty. `make flink-deploy` and the KMS deployer both run it, so the operator sees it in the deploy output and in the deployer's Job log; a prepared build carries the file in its `output/` like the other build outputs. The deployer's result (`contracts/kms-deployer`) does not change.

Alternatives:
- A field in the deployer's result. Rejected for now: it changes a contract between components for information that is already in the Job log; it can follow if XANA wants to show it.

### D6. CI reports the coverage

A make target `ladder-coverage` prints a Markdown table: the semantics suite (every query of `tests/test_sparql_semantics.py` that `classic` supports, compiled alone by the ladder, as `tests/test_sparql_ladder_semantics.py` does) and the e2e KMS (from its build's `sparql-coverage.json`). The `shacl2flink` job of `Build` appends it to `$GITHUB_STEP_SUMMARY`. For the semantics suite the denominator is the queries `classic` supports, as in the 1.0 baseline: a query neither method supports is no gap of the ladder. The numbers are reported, not gated: the semantics suite pins every refusal by name (`LADDER_REFUSED`) and a test pins the fallback shapes of the e2e KMS, so a change of the coverage changes a test.

### D7. The join count stays the ladder's

`output/sparql-ladder-joins.txt` counts the joins of the ladder's statements only; `sparql_ladder_joins.py` finds the ladder's joins in the plan by the columns only the ladder selects. `classic` statements select none of them, so the check of `tests/bats/test-shacl-flink-ladder` holds for a mixed job unchanged. A test plans a mixed build to prove it (`tests/test_flink_plan.py` runs with the whole e2e KMS).

### D8. The e2e runs the whole KMS

`make test-flink-e2e SPARQL_ENGINE=ladder` deploys `tests/e2e-kms` itself. `tests/e2e-kms/without_shapes.py`, `tests/test_e2e_without_shapes.py`, `LADDER_REFUSED_E2E` and the suites' skip lists of the dropped shapes are removed, so the ladder shard expects the alerts of the four fallback shapes too. A unit test pins which shapes of the e2e KMS fall back and why, so the list shrinks visibly as the ladder grows.

## Risks / Trade-offs

- **Mixed jobs on Flink.** The ladder's statements and `classic` statements share the validation job. Both are deployed today in separate builds; together they are proven by the plan check (`flink-plan` job) and the ladder K8s shard with the whole e2e KMS.
- **A shape moves between methods between builds.** A redeploy then replaces its `classic` statement by ladder rows or the reverse. Both write the same alert key, and a redeploy replaces the whole validation job, as today when the engine changes.
- **Silent fallback.** A build that falls back still succeeds. Mitigated by the report in the build, the deploy, CI and the pinned e2e list; the semantics suite still fails on any change of a refusal.
