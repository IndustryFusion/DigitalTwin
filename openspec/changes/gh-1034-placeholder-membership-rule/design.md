# Design

## Context

The OPC UA instance generation decides which children of an entity are instances of a placeholder member. Since #989 one rule serves both the placeholders a type defines and the ones an instance declaration adds; the specification still describes it only through declaration-added examples. This change states the rule as it is implemented and adds no behaviour.

## Decisions

### D1: One requirement for both kinds of placeholders

The existing requirement in `opcua/instance-declaration-shapes` is extended to name both kinds and gains scenarios for type-defined placeholders. `opcua/member-identity` refers to it.

Alternatives considered:
- A new requirement in `opcua/member-identity` for type-defined placeholders. Rejected: the rule would be stated twice, and the two copies could drift apart, which is the problem #1034 reports.
- A new capability for placeholder membership, moving the requirement out of `opcua/instance-declaration-shapes`. Rejected: it removes and re-adds an approved requirement for no behavioural gain; the requirement already reads as general.

### D2: Precedence and the most specific type belong to the requirement

A fixed-name member taking precedence over a placeholder, and the most specific type winning among several placeholders, decide membership as much as the name and the type do, so they are stated in the same requirement rather than left to scenarios.

Alternatives considered:
- Scenarios only. Rejected: a scenario is an example, and the requirement text is what readers and reviewers check against.

### D3: A child named as the placeholder

A child may keep the placeholder's own browse name (`<Part>`), as companion specifications do in example instances. Such a name does not match the pattern, but it is matched by name; for a fully generic placeholder the type rule still applies to it.

Alternatives considered:
- Leaving it out of the requirement. Rejected: without it the requirement says a child must match the pattern, which `<Part>` does not.

## Verification

Each scenario is checked against the generator's unit tests and owl2instances cases. Writing the end-to-end case for the scenarios that only unit tests covered (a name that only contains the pattern, a child named as the placeholder, fixed-name precedence, the most specific type) showed that a fixed-name member whose type has no rules was taken in by a placeholder; #1348 fixed that in PR #1349, which adds the case `test_placeholder_precedence`.

## Conflicts

None. The README of the OPC UA tools already states that one rule holds for both kinds of placeholders; it gains the two rules it does not mention.
