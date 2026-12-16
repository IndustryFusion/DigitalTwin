# Design

## Context

`sparql_get_all_sparql_nodes` (`lib/shacl_sparql_to_sql.py`) and `sparql_get_all_rule_nodes` (`lib/shacl_construct_to_sql.py`) say what is compiled; `classic`, `ladder` and the coverage report all read them. What they don't match is seen by nobody. `lib/query_check.py` (`make check-queries`) walks the graph itself, over `sh:targetClass` only.

The build has two ways to say that it cannot go on: `UnsupportedQueries`, a numbered list of queries with their shapes, and `UnsupportedShape`, "the following shapes cannot be compiled and would be silently unvalidated". Both stop it with status 1, and `create_sql_checks_from_shacl.py` collects them, so that one build shows everything.

Conflicts: two scenarios of `shacl2flink/sparql-expressions` contradict `shacl2flink/sparql-compilation` since #1407; the delta corrects them. The table of `docs/supported-features.md` marks `sh:targetNode` as supported.

## Decisions

### D1. Compare what the package holds with what is compiled

A new function walks the shapes as they are written: every subject of `sh:sparql` and `sh:rule`, and every constraint and rule node of it. It takes away what the two queries return, and what takes no effect (D3). The rest is left out. The reason is worked out afterwards, for the message only: the target, the missing type, the missing `sh:message` or `sh:select`, the kind of the rule, or the shape that refers to it. A form nobody has thought of still shows up, as "its form is not supported".

For a shape with a target that is compiled, every other target is left out too (`sh:targetClass` with `sh:targetNode` or `sh:target`).

Alternatives:
- One more query per unsupported form. Rejected: it finds only the forms it lists, which is how this gap came about.

### D2. The build stops

Alternatives:
- Warn, and count it in the coverage report as not compiled. The issue leaves this open. Rejected: the platform would run without a constraint that the package's author has tested, which is the failure the two existing errors are there to prevent. As the build stops, no coverage report with an uncounted query is ever written.
- Compile a constraint without `sh:message` with a default text. Rejected here: a feature of its own, with a text to agree on.

### D3. What takes no effect is not named

A deactivated constraint, rule or shape, and a shape without a target that nothing refers to: SHACL validates nothing with them. A target is any of `sh:targetClass`, `sh:targetSubjectsOf`, `sh:targetNode`, `sh:targetObjectsOf` and `sh:target`, or the shape being a class itself. `sh:target`, the custom and SPARQL targets of SHACL's advanced features, belongs here although nothing in shacl2flink reads it: without it, a shape that has no other target would pass for one without effect, and stay silent. A shape is referred to when it is the object of `sh:node`, `sh:property`, `sh:not` or `sh:qualifiedValueShape`, or a member of `sh:and`, `sh:or` or `sh:xone`, of a shape that takes effect itself. This holds for constraints. A rule is evaluated for the targets of its own shape only, so one of a shape without a target takes no effect, even if another shape applies that shape (checked with pySHACL).

Measured with pySHACL (`advanced=True`), one entity of the class, a shape `P` with `sh:targetClass` and a shape `Q` without a target that holds the constraint or the rule:

| `Q` is applied by `P` through | the constraint is evaluated | the rule fires |
|---|---|---|
| `sh:node`, `sh:and`, `sh:or`, `sh:xone`, `sh:not` | yes | no |
| `sh:property` (a property shape) | yes | no |

With a target of its own (`sh:targetClass`, `sh:target`, or an implicit class with `rdfs:Class` or `owl:Class`) both take effect; with `sh:targetClass` also when the type `sh:NodeShape` is missing.

### D4. Before anything changes the shapes

The check reads the shapes file before `expand_node_shapes` copies shapes into each other and removes the originals, and before the ladder or classic runs. Its findings join the other errors of the build. What is already named today (a constraint on a property shape that holds nothing else, a rule with `sh:targetSubjectsOf`) keeps its message and is not listed twice.

### D5. One function for the build and for `check-queries`

`lib/query_check.py` calls the same function, so both name the same.

## Risks / Trade-offs

- **A package that built before stops.** None in this repository does. The message says what to change, and that `sh:deactivated true` keeps the constraint without effect, as it was.
- **False alarms** would block a deploy. D1 subtracts exactly what the compilers read, and a test runs the check over every package, fixture and rule set of the repository and expects nothing.
