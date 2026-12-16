## Context

Both SPARQL methods read the constraints with one query that matched the constraint as an anonymous node (`?shape sh:sparql [ sh:message …; sh:select … ]`), and the severity from any `sh:sparql` node of the shape. The rule query bound the rule but filtered only the shape's `sh:deactivated`.

## Decisions

1. **Filter in the shared queries.** The constraint and the rule are bound as variables and skipped when they say `sh:deactivated true`. Both methods read the same queries, so one change covers both. Alternative: filter in each method's loop. Rejected: two places to keep equal, and the ladder files belong to another track.
2. **Severity of the constraint itself.** With the constraint bound, its `sh:severity` is read from it. Alternative: keep reading it from any `sh:sparql` node of the shape. Rejected: a switched-off constraint's severity would reach its active sibling, and two constraints with different severities produced a row per severity.

No conflict with existing specs: the requirement on deactivated shapes (#1300) stays as it is; this adds the same for the constraint and the rule themselves.
