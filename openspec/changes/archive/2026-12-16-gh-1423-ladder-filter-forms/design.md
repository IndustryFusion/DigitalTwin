# Design

## Context

`lib/sparql_ladder.py` turns a query's algebra into a tree of leaves and joins (`Query.tree`, `Query.bgp`, `Query.filter`). Two refusals come from planning, not from what the evaluator can do:

- `Query.filter` refuses a group whose inner pattern gave no tree ("a FILTER without a triple"). `Query.tree` already seeds a leading `OPTIONAL` with the leaf "`$this` is an entity" (`Leaf(rdf:type, 'E', $this)`).
- `Query.zero_or_more` refuses a variable end of `rdfs:subClassOf*` that no leaf of the tree binds. The FILTER that sets it comes after the pattern in the algebra (`Filter(expr, BGP)`).

Conflicts with existing specs and documentation: the README of shacl2flink lists "a `FILTER (NOT) EXISTS` without a pattern before it" among the forms the ladder does not support. The list is updated: `FILTER EXISTS` alone still falls back.

## Decisions

### D1. A FILTER-only group starts from the focus nodes

`Query.filter` seeds an empty pattern with the same leaf a leading `OPTIONAL` gets. In SPARQL the empty group has one solution with nothing bound. SHACL evaluates it with `$this` bound to each focus node. The ladder compiles shapes with a target class only, whose focus nodes are the instances of that class, so the leaf gives exactly that. It refuses an attribute as `$this` (`sh:targetSubjectsOf`) before it reads the pattern. `NOT EXISTS` then becomes the anti join it already is after a triple.

Alternatives:
- A special statement for "attribute missing". Rejected: it would be a second compilation path, while the anti join already exists.

### D2. An IRI set by a FILTER fixes the end of `rdfs:subClassOf*`

Before the inner pattern is planned, `Query.filter` collects the conjuncts `?v = <IRI>` of its expression. A variable is pinned when, in the outermost group of the query or of a `NOT EXISTS`, it occurs only as an end of `rdfs:subClassOf*`: not in another triple, not as the target of a `BIND`, not bound by the enclosing pattern. At least one such path must stand outside every `OPTIONAL`. Where an `OPTIONAL` alone holds it, the variable may be unbound, and a pinned one would never be. For a pinned variable:
- the star takes the IRI as its end, which the ladder supports (the closure in the knowledge plus the zero-length step);
- the variable resolves to the IRI wherever the group reads it, so the FILTER itself becomes `<IRI> = <IRI>`.

Both give the same solutions as SPARQL. The star with a variable end and the filter keep exactly the rows where that end is the IRI, and the pinned star has those rows.

A nested `NOT EXISTS` sees the pins of the patterns around it. Its own pins end with it: outside, the variable is unbound, and another `NOT EXISTS` may give the same name another IRI.

Alternatives:
- Plan the star after the FILTER, with the end bound by the filter's value. Rejected: the planner puts FILTERs on the tree after it is built, so the star would need a second planning pass.
- Pin literals too. Rejected: `rdfs:subClassOf*` relates classes, which are IRIs.

## Risks / Trade-offs

- **A variable that only seems free.** If the pin check missed a binding, the FILTER would be dropped where it still mattered. Mitigated: the check covers every triple and `BIND` of the group, and the scenario "Bound elsewhere too" pins the case. The semantics suite compares every compiled query with classic and with SPARQL itself.
- **Coverage moves, SQL does not.** The ladder's statements are unchanged, so the join count and the Flink plan do not change. Only `rdf` rows are added for the shapes that leave the fallback.
