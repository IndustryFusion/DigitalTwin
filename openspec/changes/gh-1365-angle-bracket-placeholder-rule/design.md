# Design

## Context

An OPC UA member is a placeholder when its browse name is in angle brackets, and placeholders usually have the modelling rule `OptionalPlaceholder` or `MandatoryPlaceholder`. A model may still give such a member the rule `Optional` or `Mandatory`:
- the public Pumps example re-declares its type's placeholder `<Drive>` with `Optional`;
- other models declare an angle-bracket member with `Optional` or `Mandatory` only.

Since #1366 (PR #1367), the instance generation treats every angle-bracket member as a placeholder and takes the count from the rule. This change states that rule. It adds no behaviour.

## Decisions

### D1: The angle brackets make the placeholder; the rule sets the count

An object member whose browse name is in angle brackets is a placeholder whatever its modelling rule. Variables are not covered: their placeholders are out of scope, and #1366 changed only object members.
- Its instances are found by name and type, as for any placeholder.
- Each instance belongs to the one attribute and has its own `datasetId`.
- The modelling rule only sets the count: `Optional` at most one instance, `Mandatory` exactly one, a placeholder rule any number.
- Two children under an `Optional` `<X>` stay two instances, and the count is reported. Nothing is dropped or merged.

Alternatives considered:
- The modelling rule decides, so an `Optional` `<X>` is an ordinary member. Rejected: its children have free names, so as an ordinary member it would take in none of them, and a name in angle brackets is the model's own statement that the member is a placeholder.
- The rule decides for the count, and `<X>` instances share one default `datasetId`. Rejected: several children would become one NGSI-LD instance, and data would be lost.
- An angle-bracket member without a placeholder rule is a modelling error that is only reported. Rejected: the public Pumps example uses that form, and it is valid there.

### D2: A re-declared placeholder stays the type's placeholder

When a declaration re-declares a type's placeholder under the same name in angle brackets (Pumps: the `Ports` declaration of `PumpType` re-declares `PortsGroupType`'s `OptionalPlaceholder` `<Drive>` with `Optional`), the member is still that placeholder: the re-declaration adds no member of its own and does not count as a fixed-name member. Since #1348 (PR #1349), a name in angle brackets is never a fixed-name member.

Alternatives considered:
- The re-declaration's rule limits the type's placeholder to one instance. Rejected: the re-declaration adds no member, so no shape of its own would carry the limit, and the Pumps example output would change for no stated need.

### D3: A new requirement, next to the membership requirement

*Membership of a placeholder is decided by name where the name can decide it* says which children are instances of a placeholder; this rule says which members are placeholders and how many instances they may have. It is a separate requirement that refers to the membership requirement instead of restating it.

Alternatives considered:
- Extending the membership requirement. Rejected: it is at 498 of 500 characters, and the two rules answer different questions.
