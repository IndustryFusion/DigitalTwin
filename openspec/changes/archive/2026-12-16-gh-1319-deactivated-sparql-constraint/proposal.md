Issue: #1319

# Proposal

## Why

SHACL allows `sh:deactivated true` on an `sh:SPARQLConstraint` and on an `sh:SPARQLRule` themselves, not only on their shape. SemForge's Switch off (semforge-sdk/switched-off-shapes) writes it on a single SPARQL constraint. shacl2flink skips only a deactivated shape's SPARQL (#1300). A switched-off constraint is still compiled and raises alerts, and a switched-off rule still constructs, while pySHACL ignores both. This is a broken contract between SemForge and the compiler.

## What Changes

- shacl2flink, both methods: an `sh:sparql` constraint or `sh:rule` rule that says `sh:deactivated true` contributes no statement. The other constraints and rules of its shape are compiled as before.
- The severity of a SPARQL constraint is read from the constraint itself, so a switched-off constraint's severity no longer reaches its active sibling.

## Capabilities

### Modified Capabilities
- `shacl2flink/sparql-expressions`: a deactivated SPARQL constraint or rule is not compiled.

## Out of Scope

- `sh:deactivated` on other SHACL-AF rule kinds (`sh:TripleRule`), which shacl2flink does not compile.
- SemForge's query check (`check_queries`) keeps checking a switched-off query, so that it is still valid when switched on again.

## Impact

shacl2flink only (the classic and the ladder method read the constraints and rules through the same queries). No contract between components changes: the compiler now follows the contract SemForge already writes (semforge-sdk/switched-off-shapes). The generated SQL of packages without such a flag is unchanged.
