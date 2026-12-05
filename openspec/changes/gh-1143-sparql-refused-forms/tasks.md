# Tasks

## 1. Tests first

- [ ] 1.1 In `tests/test_sparql_semantics.py`, move the refused cases of forms 1 (another name: of an entity, read on, as a target, of an entity by its IRI), 3 (read again after an optional, read again after an optional first) and 4 (an entity by its IRI in an optional) into the compiled cases with rdflib as the oracle. Add a re-read where the `OPTIONAL` finds nothing and the re-read finds something, and an alias compared with an IRI. Verified: the moved cases fail on main and are listed by name in the failure.
- [ ] 1.2 Keep refused, with the new reasons: "another name, in an optional" (an entity `BIND` in a group that does not bind it), a re-read sharing a variable other than the entity with the `OPTIONAL`, and every form-2 case. Verified: `test_what_is_not_compiled_is_refused_by_name` names the reason for each.
- [ ] 1.3 In `tests/test_sparql_ladder_semantics.py`, run the cases of 1.1 through the ladder. Expect a ladder refusal by name for "another name, in an optional" and for the cases that keep a `FILTER` inside the `OPTIONAL`. Verified: "another name, in an optional" fails on main (the ladder answers wrongly) and the other cases pass.

## 2. Classic engine

- [ ] 2.1 D4: compile an entity named by its IRI inside an `OPTIONAL` or a group as a constant condition on its attribute table. Verified: the form-4 cases of 1.1 pass.
- [ ] 2.2 D1: compile `BIND(?p AS ?q)` of an entity as an alias of `?p`'s table: attribute reads, relationship targets and comparisons of `?q`. Verified: the form-1 cases of 1.1 pass, and "another name, in an optional" is still refused with the D2 reason.
- [ ] 2.3 D3: give a re-read of an attribute after an `OPTIONAL` that read it a fresh alias and inner-join it; refuse a re-read sharing a variable other than the entity, naming the variable. Verified: the form-3 cases of 1.1 and 1.2 pass, as do "one value in two places" and "the same attribute inside".
- [ ] 2.4 Verified: the whole classic SPARQL suite (`tests/test_sparql_semantics.py`, the SQL tests with SPARQL constraints and rules, `kms-constraints`) passes unchanged otherwise.

## 3. Ladder

- [ ] 3.1 D2: refuse an entity `BIND` inside an `OPTIONAL` or a group that does not bind the entity, before the tree is built, naming the shape and the `BIND`. Verified: the case of 1.3 and a build with `SPARQL_ENGINE=ladder` of a KMS holding it exit non-zero with that message (scenario "Another name for an entity the group does not bind").
- [ ] 3.2 Verified: `tests/test_sparql_ladder_semantics.py` passes, including the parity of 1.3 (scenario "Another name, a re-read, a certain entity").

## 4. Documentation and checks

- [ ] 4.1 Update the SPARQL section of `docs/supported-features.md`: the three forms compile, and the cases that stay refused are listed with their reasons. Verified by reading against the spec deltas.
- [ ] 4.2 Probe the design's open question: a value `BIND` inside a group that does not bind its variable, in both engines against rdflib. Verified: the result is written in the PR. A wrong answer is filed as a follow-up issue, together with form 2 (the typed comparison of knowledge literals).
- [ ] 4.3 `flake8` and `make lint` of shacl2flink pass, and CI's Build and the Flink e2e shards (`flink`, `flink-ladder`) are green. Verified on the PR's checks.

## Workflow follow-up

- Form 2 is followed up in #1286.
- Archive the change after the implementation is merged.
