Issue: #1034

# Proposal

## Why

`opcua/instance-declaration-shapes`, requirement *Membership of a placeholder is decided by name where the name can decide it*, reads as a general rule, but its scenarios only cover placeholders that an instance declaration adds. Since #989 (PR #1028) the OPC UA instance generation applies the same rule to placeholders that a type defines, and no requirement describes that. Two parts of the rule are not stated at all: a member with a fixed name takes precedence over a placeholder, and of several placeholders that take in a child, the one of the most specific type is taken. `opcua/member-identity`, *Placeholder instances may be in any namespace*, refers to "its name and its type as for a placeholder in its own namespace" without saying where that rule is.

## What Changes

- The membership requirement in `opcua/instance-declaration-shapes` states that it holds for type-defined and for declaration-added placeholders, that a child named as the placeholder itself is an instance, that a fixed-name member takes precedence, and that the most specific type wins among several placeholders. New scenarios cover a type-defined placeholder with a subtype child and a wrong-typed child, a name that only contains the pattern (`MyItem3` for `Item<no>`), a child named `<Part>`, fixed-name precedence and the most specific type.
- `opcua/member-identity`, *Placeholder instances may be in any namespace*, refers to that requirement instead of restating it.
- No behaviour changes: the requirements describe what the instance generation does since #989, with the fixed-name precedence for members whose type has no rules fixed by #1348 (PR #1349). The owl2instances case `test_placeholder_precedence` from #1349 covers the scenarios that only unit tests covered before, and the README names the two rules it does not mention yet.

## Capabilities

### New Capabilities

### Modified Capabilities
- `opcua/instance-declaration-shapes`: the membership requirement covers type-defined placeholders, fixed-name precedence and the most specific type.
- `opcua/member-identity`: the placeholder namespace requirement refers to the membership requirement.

## Impact

- **opcua**: specification only; no change to the generator or its tests. Two sentences in `semantic-model/opcua/README.md`. Generated shapes and instances are unchanged.
- **Contracts**: no contract between components changes.

## Out of Scope

- Any change to how membership is decided, including reporting a wrong-typed child of a fully generic placeholder.
- Placeholders of variables and their value constraints.
- The namespace rule for members with a fixed name.
