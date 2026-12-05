Issue: #1143

## Why

The classic SPARQL compilation refuses four forms by name, because its SQL would answer otherwise than SPARQL (gh-1107, design D9). Three of them are plain SPARQL that authors write and that both engines can express in SQL:
- an entity under another name;
- an attribute read again after the `OPTIONAL` that reads it;
- an entity named by its IRI inside an `OPTIONAL` or a group.

The ladder does not refuse them, and for one it answers wrongly today. A `BIND(?p AS ?q)` inside an `OPTIONAL` sees `?p` from outside the group, because the ladder keeps one scope for the whole query. Where SPARQL finds two entities, the ladder finds one.

## What Changes

- **An entity under another name:** `BIND(?p AS ?q)` with `?p` an entity, and `?q` read on (an attribute of `?q`, `?q` as a target, `?q` compared), compiles in classic and answers what SPARQL answers.
- **A `BIND` inside a group that does not bind what it names:** both engines refuse it by name instead of answering wrongly. For an entity the ladder answered wrongly; for a value (`OPTIONAL { … BIND(?l AS ?k) }` with `?l` bound outside), found while implementing, both engines did.
- **A re-read after an `OPTIONAL`:** an attribute read again after an `OPTIONAL` that reads it compiles in classic, when the two reads share no variable but the entity. The re-read is a pattern of its own, joined like any other.
- **A certain entity in a group:** an entity named by its IRI inside an `OPTIONAL` or a group compiles in classic, and its attribute is that entity's attribute.
- **Still refused by name, in both engines,** with a reason that says why:
  - an attribute read again after an `OPTIONAL` that shares a variable other than the entity with it;
  - a `BIND` inside an `OPTIONAL` or a group whose expression names a variable that the group does not bind before it, an entity or a value.
- **Tests:** the cases the classic test suite refuses today become compiled cases, with rdflib as the oracle, and the ladder runs them too. The documentation of SPARQL expressions lists the forms anew.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `shacl2flink/sparql-expressions`:
  - "A compiled expression answers what SPARQL answers" gains scenarios for the three forms.
  - "What is not supported is refused by name" keeps only the forms that stay refused.
- `shacl2flink/sparql-compilation`:
  - "The methods report the same" gains a scenario saying that both methods give the same verdicts for these forms.
  - "The ladder fails loud" gains a scenario for a `BIND` inside a group that does not bind what it names.

## Out of Scope

- **One variable for an attribute value and a literal of the knowledge** (the fourth form of D9) stays refused. Compiling it needs a typed comparison of the knowledge's literals with the platform's untyped values, and a join key that Flink still plans as an equi-join. It goes to a follow-up issue, #1286.
- **A constant inside a blank node of the knowledge** stays refused, as do the loose ends ("Loose ends" scenario).
- **The SPARQL join optimisation and sharing of either engine:** unchanged.

## Impact

- **Code:** `semantic-model/shacl2flink/lib/sparql_to_sql.py` (classic: `translate_extend`, `translate_join`, `grouped`), `lib/bgp_translation_utils.py` (table aliases of a re-read and of an entity named by its IRI), and the ladder's query check (the refusal of an entity `BIND` inside a group that does not bind it).
- **Tests:** `tests/test_sparql_semantics.py`, `tests/test_sparql_ladder_semantics.py`.
- **Docs:** `docs/supported-features.md`.
- **Contracts between components:** none change. The generated SQL tables, topics and alerts keep their form; only queries that were refused before now compile.
