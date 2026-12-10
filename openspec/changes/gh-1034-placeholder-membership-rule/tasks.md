# Tasks

## 1. Verification and tests

- [ ] 1.1 Map every scenario of the delta specs to the existing tests of the OPC UA tools (the placeholder unit tests of the shape library and the owl2instances cases), and confirm that the generator behaves as each scenario states. Verified by a per-scenario list in the PR body (scenario → unit test → end-to-end case); a scenario the generator does not meet stops the change and is reported on the issue.
- [ ] 1.2 Confirm that the owl2instances case `test_placeholder_precedence` (added by #1349) covers the scenarios that only unit tests covered: `MyItem3`, a child named `<Part>`, `Inner` with a type without rules, `Sensor1` and `Group1`, each under the attribute its scenario names. Verified by reading its expected instances and by `tests/owl2instances/test.bash` passing in CI.
- [ ] 1.3 Run the lint and unit tests of `semantic-model/opcua` as in the Build workflow. Verified by the opcua-tools job passing; this change touches no generator code, so its coverage is unchanged.

## 2. Documentation

- [ ] 2.1 State in the placeholder section of `semantic-model/opcua/README.md` that a fixed-name member takes precedence over a placeholder and that of several placeholders the one of the most specific type is taken. Verified by review against the documentation requirement of `opcua/instance-declaration-shapes`.

## 3. Specification

- [ ] 3.1 Validate the change. Verified by `openspec validate --all --strict` passing and every modified requirement within 500 characters.
