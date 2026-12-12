# Tasks

## 1. Verification and tests

- [x] 1.1 Map every scenario of the delta spec to the tests of the OPC UA tools and confirm that the generator behaves as each scenario states:
  - the two angle-bracket scenarios → the unit tests `TestAngleBracketPlaceholderCount` of the shape library and the owl2instances case `test_placeholder_rule_count` (added by #1366);
  - the re-declared placeholder → the owl2instances case `test_pumps_instanceexample` and the unit test `test_a_placeholder_name_with_another_modelling_rule_is_no_fixed_member` of `declares_fixed_member` (`<Drive>` with the rule `Optional`, added by #1348).

  Verified by a per-scenario list in the PR body (scenario → unit test → end-to-end case). A scenario the generator does not meet stops the change and is reported on the issue.
- [x] 1.2 Confirm from the expected instances of `test_placeholder_rule_count` and `test_pumps_instanceexample` that each instance sits under the attribute its scenario names, with the `datasetId` it names, and from the expected validation result that `has<X>` reports more than one value. Verified by reading the expected files and by `tests/owl2instances/test.bash` passing in CI.
- [ ] 1.3 Run the lint and unit tests of `semantic-model/opcua` as in the Build workflow. Verified by the opcua-tools job passing; this change touches no generator code, so its coverage is unchanged.

## 2. Documentation

- [x] 2.1 State in the placeholder section of `semantic-model/opcua/README.md` that a name in angle brackets makes a placeholder whatever its modelling rule, and that the rule only limits the count. Verified by review against the documentation requirement of `opcua/instance-declaration-shapes`.

## 3. Specification

- [x] 3.1 Validate the change. Verified by `openspec validate --all --strict` passing and the added requirement being within 500 characters.
