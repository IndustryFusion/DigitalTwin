## Context

See proposal.md for why. The classic engine compiles a query pattern by pattern:
- **Entities:** each entity variable gets a table named after the variable.
- **Attributes:** each attribute read gets a table named after its subject and attribute (`{SUBJ}{ATTR}TABLE`).
- **OPTIONALs and groups:** these become parenthesised `LEFT JOIN`s.

Three of the four forms that design D9 of gh-1107 refuses come from that naming:
- **Form 1:** a second name for an entity has no table of its own, so `?q <attr>` finds no table to join.
- **Form 3:** a second read of the same attribute after an `OPTIONAL` gets the same table name as the read inside it, so it becomes a condition on the possibly empty `OPTIONAL` table.
- **Form 4:** an entity named by its IRI inside a group refers to its table from inside the group's parentheses, where that table is not visible.

The ladder compiles a query into a tree of levels and keys its joins on an environment of variable bindings.
- It already answers forms 1, 3 and 4 as SPARQL does when no `FILTER` is inside the `OPTIONAL`. Its own "a `FILTER` inside an `OPTIONAL`" refusal covers the rest.
- Its environment is global. So a `BIND(?p AS ?q)` inside an `OPTIONAL` that does not bind `?p` still sees the outer `?p`, and the ladder answers wrongly. SPARQL finds two entities where the ladder finds one.

Today `tests/test_sparql_semantics.py` holds these cases in its refused list. The ladder's semantics test does not run them.

## Goals / Non-Goals

**Goals:**
- Both engines answer forms 1, 3 (without a shared variable) and 4 as rdflib does, on SQLite and on Flink.
- The ladder no longer gives a wrong answer for an entity `BIND` inside a group.

**Non-Goals:**
- Form 2, the typed comparison of knowledge literals with attribute values; it goes to a follow-up issue.
- Any change of the join structure or sharing of either engine beyond the aliases below.
- New SPARQL features.

## Decisions

### D1: Another name is an alias of the entity's table (classic)
`BIND(?p AS ?q)` with `?p` an entity makes `?q` an entity variable whose table is `?p`'s table. Reading `?q` reads `?p`'s table:
- an attribute of `?q` joins on `?p`'s id;
- `?q` as a target compares with `?p`'s id;
- `?q` compared is `?p`'s id.

No second entity table is created.
- *Alternative: a second entity table joined on id equality.* It gives the same answer with one more join per alias on Flink, for nothing.
- *Alternative: rewrite the query and substitute `?p` for `?q` before compiling.* The rewrite has to respect `BIND`'s scope as well, so it is no simpler, and the reason in a refusal would then name a variable the author did not write.

### D2: A BIND inside a group that does not bind what it names is refused in both engines
SPARQL evaluates `Extend(P, ?q, expr)` over the solutions of `P` alone: a variable of `expr` that the group does not
bind before the `BIND` is unbound there, and so is `?q`, whether `expr` names an entity or a value.
- **One rule, one place:** `lib/sparql_scope.py` walks the query's algebra and refuses an `Extend` whose expression
  names a variable its input cannot bind. `$this` counts as bound (SHACL binds it before the query runs), and a
  pattern inside `EXISTS` is not looked into (the outer bindings are substituted into it).
- **Classic:** it raises the refusal before it translates the query; the reason names the `BIND` as written and the
  variable.
- **Ladder:** it raises the same refusal before it builds its tree, naming the shape. The message does not suggest
  `SPARQL_ENGINE=classic`, which refuses it too.
- **Why a value too:** the open question of the proposal, probed against rdflib: `$this ex:limit [ ngsild:hasValue ?l ]
  . OPTIONAL { $this ex:speed [ ngsild:hasValue ?v ] BIND(?l AS ?k) } FILTER(bound(?k))` finds nothing in SPARQL, and
  five entities in both engines; `BIND(?l + 1 AS ?k)` likewise. Both engines read the outer `?l`.
- *Alternative: scope the engines' variables per group and compile the unbound case.* That is correct SPARQL, but an
  unbound name is almost never what an author means, and it widens the joins of both engines.

### D3: A re-read after an OPTIONAL gets a table of its own (classic)
A read of an attribute after an `OPTIONAL` that reads the same attribute of the same subject gets a fresh alias (a suffix, as the subqueries of `EXISTS` already get) and is inner-joined as a new pattern.
- **Shared variables:** when the two reads share no variable but the entity, there is no condition between them, so SPARQL's compatibility rule (an unbound variable is compatible with any value) needs no `IS NULL OR …` in the join.
- **Still refused:** a shared variable would need exactly that non-equi condition in Flink's join, so that case stays refused, with a reason naming the shared variable.
- *Alternative: compile the shared case as `opt.v IS NULL OR opt.v = new.v`.* Flink then plans a non-equi join for every such query. That is left for when someone needs it.

### D4: An entity named by its IRI inside a group is a constant (classic)
Inside an `OPTIONAL` or a group, an entity named by its IRI is not referenced through an outer table. Its attribute table's entity id is compared with the constant IRI, inside the group's parentheses.
- *Alternative: create the entity's table inside the group.* That is one more join, with the same answer.

### D5: Tests use rdflib as the oracle and run both engines
- **Classic:** the refused cases of `tests/test_sparql_semantics.py` that this change compiles move into its compiled cases. They are compared with rdflib on the same models.
- **Ladder:** the same cases go into the ladder's parity set, so `tests/test_sparql_ladder_semantics.py` runs them through the ladder too.
- **Refusals:** the cases that stay refused remain in the refused list, with their new reasons, for both engines.
- **Weak case:** "read again after an optional that finds nothing" proves little, because SPARQL answers nothing there. A case is added where the `OPTIONAL` finds nothing and the re-read finds something.

A Flink e2e case is not needed: the SQL shapes are the existing ones (an alias, an inner join, a constant condition). The SQLite and Flink dialects already agree on them, as the existing scenario "On Flink" covers for the same constructs.

## Risks / Trade-offs

- **[Risk]** Table names come from variable names in many places of the classic engine. An alias that one place does not resolve gives a wrong join, not an error. → Mitigation: every compiled case is compared with rdflib, including an alias used in a relationship target and in a comparison. The whole classic suite has to stay green.
- **[Risk]** A fresh alias for a re-read could also be picked for a read that is not a re-read. → Mitigation: the alias is only given when the same subject and attribute were read inside an `OPTIONAL` before. The existing "one value in two places" and "the same attribute inside" cases stay in the suite.
- **[Trade-off]** The shared-variable re-read and the unbound entity `BIND` stay refused. Authors get a named reason and a rewrite hint instead of an answer.

## Migration Plan

None. Queries that were refused now compile; nothing that compiled before changes. A package containing these forms used to fail its build, so no deployed validation contains them.

## Open Questions

- Answered while implementing: a `BIND` of a *value* inside a group that does not bind the expression's variable
  answered wrongly in both engines. It is refused with the entity case (D2), as decided for #1143.
