Issue: #1365

# Proposal

## Why

`opcua/instance-declaration-shapes` describes how a child becomes an instance of a placeholder member. It does not say what makes a member a placeholder in the first place. OPC UA marks a placeholder in two ways: by its browse name in angle brackets (`<Drive>`), and by a placeholder modelling rule (`OptionalPlaceholder`, `MandatoryPlaceholder`). The two can disagree:
- the public Pumps example re-declares its type's placeholder `<Drive>` with the rule `Optional`;
- a model may declare an angle-bracket member with `Optional` or `Mandatory` only.

Since #1366 (PR #1367), the OPC UA instance generation decides by the angle brackets, and the rule only limits how many instances the member may have. No requirement says so. A later change that followed only the modelling rule could break the Pumps example or merge several instances into one.

## What Changes

- A new requirement in `opcua/instance-declaration-shapes`: an object member whose browse name is in angle brackets is a placeholder whatever its modelling rule.
  - Its instances are found as the membership requirement states.
  - Each instance is an instance of the one attribute, identified by its own `datasetId`.
  - The rule limits the count: `Optional` at most one instance, `Mandatory` exactly one, a placeholder rule any number.
  - A declaration that re-declares a type's placeholder under its name in angle brackets leaves it that placeholder.
- Scenarios:
  - two children under an `Optional` `<X>`, which stay two instances, and the count is reported;
  - a `Mandatory` `<Y>` whose type has no rules of its own;
  - the Pumps `<Drive>`.
- No behaviour changes: the requirement describes what the instance generation does since #1366 (PR #1367). Its tests are `test_placeholder_rule_count` and `test_pumps_instanceexample` (owl2instances cases), with the shape library's unit tests.
- The README names the rule.

## Capabilities

### New Capabilities

### Modified Capabilities
- `opcua/instance-declaration-shapes`: a new requirement on what makes a member a placeholder and how its modelling rule limits the count.

## Impact

- **opcua**: specification and one README paragraph. No change to the generator or its tests. Generated shapes and instances are unchanged.
- **Contracts**: no contract between components changes.

## Out of Scope

- A placeholder modelling rule on a member whose name has no angle brackets: that is already a placeholder, unchanged.
- Placeholders of variables and their value constraints.
- How membership is decided: see *Membership of a placeholder is decided by name where the name can decide it*.
