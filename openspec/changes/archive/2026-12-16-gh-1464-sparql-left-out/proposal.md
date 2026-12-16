# Proposal

Issue: #1464

## Why

shacl2flink reads the SPARQL constraints and rules of a package with two queries that expect one particular form. Valid SHACL of another form matches neither query and is left out: the build exits with 0, prints nothing, and the ladder's coverage report doesn't count it. pySHACL and SemForge do check it, so a package passes its tests while the platform never raises the alert.

The issue names three targets. Measured on main (3cc40387) with both methods, these are left out without a word:

| Form | `sh:sparql` | `sh:rule` |
|---|---|---|
| target `sh:targetNode`, `sh:targetObjectsOf`, `sh:target` (a SPARQL target), or an implicit class (the shape is a class itself) | left out | left out |
| `sh:targetClass` together with `sh:targetNode` or `sh:target` | compiled for the class only | compiled for the class only |
| a shape without the type `sh:NodeShape` | left out | left out |
| a shape without a target, reached from another one through `sh:node`, `sh:and` or `sh:not` | left out | - (*) |
| inside a property shape that holds something else that compiles, such as `sh:minCount` | left out | - (*) |
| a constraint without a `sh:message` of its own, which SHACL allows, or without a `sh:select` | left out | - |
| a rule which is no `sh:SPARQLRule` (`sh:TripleRule`) | - | left out |

(*) Not compiled, and without effect in SHACL as well: a rule is for the targets of its own shape (checked with pySHACL).

A rule with `sh:targetSubjectsOf`, and a SPARQL constraint on a property shape that holds nothing else, already stop the build by name.

None of the 126 SPARQL constraints and rules in this repository's packages, fixtures and rule sets has one of these forms.

## What Changes

- **The build names what it leaves out, and stops.** After reading the shapes it compares the active SPARQL constraints and rules of the package with those it compiles. Each one that is left over is listed with its shape and the reason, all in one build and together with the queries that cannot be compiled, and the build exits with a non-zero status. Both methods behave alike.
- **`make check-queries` lists the same**, without a build.
- **`docs/supported-features.md`** lists the targets and forms that are read. Today its table marks `sh:targetNode` as supported, with an example that uses `sh:targetClass`.
- **Two outdated scenarios** of `shacl2flink/sparql-expressions` still say that a build with `ladder` fails for a sub-attribute and for `sh:targetSubjectsOf`. Since #1407 such a shape is compiled by `classic`. They are corrected, with the two sentences in the documentation that say the same.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-expressions`: new requirements "No SPARQL constraint or rule is left out silently" and "What takes no effect in SHACL is not named as left out"; the requirements "The new forms compile with both methods as far as the ladder allows" and "Only the classic method compiles an attribute target" follow the fallback of #1407.

## Impact

- Component: `semantic-model/shacl2flink` (`create_sql_checks_from_shacl.py`, `lib/`, `check_queries.py`, the documentation).
- **A package that holds such a constraint or rule built before and stops now.** Its constraint never had an effect on the platform. This belongs in the release notes.
- A deploy of such a package through the KMS deployer fails in its build step, before anything on the platform changes, as for a query that cannot be compiled.
- SemForge calls the check of `lib/query_check.py` for a package's queries, so it shows the new findings with the others. Its own code doesn't change; a test of the implementation confirms that its list takes a finding without a query.
- The SQL of every other package is unchanged.

## Out of Scope

- Compiling these targets and forms, a default message among them.
- The check mode of `query_check` for attribute targets (#1322).
- Parts of SHACL other than `sh:sparql` and `sh:rule`.
