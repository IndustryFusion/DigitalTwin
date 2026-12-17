# Proposal

Issue: #1485

## Why

A shape `Q` with a target of its own holds a SPARQL constraint, and another shape `P` applies `Q`, for example with `sh:node`. SHACL evaluates the constraint for the targets of `Q` and for every node that `P` passes to `Q`. shacl2flink compiles it for the targets of `Q` only. The build exits with 0 and says nothing: the check of #1464 asks whether a constraint is compiled, not for which nodes. SemForge, which uses pySHACL, reports a violation that the platform never raises.

Checked with pySHACL: an entity of class `A` that violates the constraint of `Q`, whose target is class `B`. `P` has the target `A` and applies `Q`:

| `P` applies `Q` through | pySHACL | shacl2flink |
|---|---|---|
| `sh:node`, `sh:and`, `sh:or`, `sh:xone` | the violation is reported | nothing is named, the constraint isn't checked |
| `sh:not` | an entity that satisfies `Q` is reported | nothing is named, `Q` is taken without its constraint |

None of the 20 files with SPARQL shapes in this repository applies a shape that holds a compiled SPARQL constraint.

## What Changes

- **The build names such a constraint and stops**, with both shapes and the way one applies the other, together with the other findings of #1464. Both methods behave alike, and `make check-queries` and SemForge show the same.
- **It isn't named when the nodes are checked anyway**: every way to `Q` uses `sh:node`, `sh:and` and properties only, and the nodes passed belong to a target class of `Q` or a subclass of one, by the shapes and the knowledge.
- **The message says what helps**: give `Q` the class of those nodes as a further `sh:targetClass`.
- `docs/supported-features.md` describes the case.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-expressions`: "No SPARQL constraint or rule is left out silently" also covers the nodes another shape passes; a new requirement says when they are covered already.

## Impact

- Component: `semantic-model/shacl2flink` (`lib/sparql_nodes.py`, `lib/query_check.py`, `check_queries.py`, the tests and the documentation), and one call in SemForge-SDK, which hands over the knowledge.
- **A package with such a constraint built before and stops now.** The constraint never had an effect for those nodes. This belongs in the release notes.
- The SQL of every other package is unchanged.

## Out of Scope

- Compiling the constraint for the nodes another shape passes.
- Rules: SHACL evaluates a rule for the targets of its own shape only.
