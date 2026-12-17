<!-- Pull Requests are accepted only from members of the IndustryFusion Foundation: https://github.com/IndustryFusion/DigitalTwin/blob/main/CONTRIBUTING.md#who-can-contribute -->

## Summary

<!-- What this Pull Request does. -->

<!-- With an OpenSpec change: "Refs #<issue>", the archive commit closes the issue. Without one: "Closes #<issue>". -->
Issue: #<!-- issue number -->
OpenSpec change: <!-- `openspec/changes/gh-<issue>-<summary>/`, or "none" -->

## Type

- [ ] Change without a specification (bug fix, dependency update, security fix, chore)
- [ ] OpenSpec change: specification only (awaiting the `spec-approved` label)
- [ ] OpenSpec change: implementation (this Pull Request carries `spec-approved`)
- [ ] OpenSpec change: archive of a merged change

## Checked automatically (CI)

- [ ] `Build` and the `K8s e2e` shards selected by the changed paths pass (they don't run if only `openspec/` changed; label `e2e-all` for every shard, `e2e-full` for the full self-hosted run)
- [ ] `openspec validate --all --strict` passes, if `openspec/` changed

## Requires human review

- [ ] The change needs no specification, or the proposal reflects the issue and its out-of-scope items are acceptable
- [ ] Requirements are testable and architectural implications are stated
- [ ] Implementation does not change approved requirements
- [ ] Each spec scenario is verified (list results below)
- [ ] A unit test and an end-to-end test fail without the change, or the section Tests says why one is not applicable

## Tests

<!-- Both fail without this change. If one is not applicable, say why: https://github.com/IndustryFusion/DigitalTwin/blob/main/CONTRIBUTING.md#tests -->
- Unit test:
- End-to-end test:

## Verification results

<!-- Per scenario: how it was verified and the result. Note any limitations. -->
