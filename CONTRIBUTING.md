# Contributing

## Who can contribute

- Everyone is welcome to open an issue for a bug or a feature, and to comment on issues.
- Code contributions (Pull Requests) are accepted only from members of the IndustryFusion
  Foundation. Pull Requests from others are closed.
- How to become a member: https://industry-fusion.org.

Automatic dependency updates (Dependabot) are not affected.

## How changes are made

The IndustryFusion Process Data Twin uses specification-driven development with
[OpenSpec](https://github.com/Fission-AI/OpenSpec) where it pays off: new behaviour and
contracts between components are specified and approved before they are implemented, and
stay traceable from their GitHub Issue to their Pull Request and archived specification.

## Which changes need a specification?

| Change | Process |
|---|---|
| New feature, or behaviour visible to users or other components | Specification first |
| Change to a contract between components, e.g. message formats, topics or attribute forms | Specification first |
| Research or spike with an open outcome | Explore first, then write the specification from the result |
| Bug fix | An issue is enough. Add a scenario if the bug exposes a broken contract between components |
| Dependency updates, security fixes, chores | An issue is enough |

Components without specifications keep working as before. A capability gets its first
specification when a change that needs one touches it. Nobody has to specify existing
behaviour up front.

A change without a specification is an ordinary Pull Request of a member which closes its
issue. It follows [Tests](#tests) and [Conventions](#conventions), too; the
[lifecycle](#lifecycle) is for changes with a specification.

### Contracts between components

Some rules between components are specified, so that a change to one component finds what
relies on it:

- [contracts/opcua-live-data](openspec/specs/contracts/opcua-live-data/spec.md):
  the path from an OPC UA server to the context broker, through `semantic-model/opcua`,
  `semantic-model/dataservice`, `NgsildAgent` and `KafkaBridge`. Each rule names who
  produces it and who relies on it.

Changing one of these rules is a change to a contract between components, so it needs an
approved specification change, and the consumers it names must be checked.

## Tests

Every change is proven by a unit test **and** an end-to-end test, where applicable:

- A change comes with a unit test and an end-to-end test that fail without it. The Pull
  Request names both.
- Where one of them isn't applicable, such as for documentation, the Pull Request says
  why. That a test would be slow, or would have to stop a component, is no reason: the
  end-to-end tests run in shards, and such a test can get its own.
- A test done by hand can support a change, but doesn't replace an automatic one.

## Lifecycle

| # | Step | Who | Automated? |
|---|---|---|---|
| 1 | Open a feature issue | Anyone | Manual |
| 2 | Create the OpenSpec change proposal | Agent, started by a maintainer | Agent-assisted |
| 3 | Review the specification | Maintainers | Manual |
| 4 | Approve: add the `spec-approved` label | Any maintainer | Manual |
| 5 | Plan and implement the tasks | Agent, started by a maintainer | Agent-assisted |
| 6 | Verify | CI + maintainers | Partly: CI validates artifacts and runs the tests; humans review behaviour |
| 7 | Merge | Maintainer | Manual |
| 8 | Archive the change, which closes the issue | Agent or maintainer | Agent-assisted (`/opsx:archive`) |

### 1. Propose a feature

Open an issue with the **Feature request** form. Describe the problem, the desired outcome
and, if you can, how to tell that it works. You do not need to write code or install
OpenSpec.

### 2. Create the change proposal

A maintainer asks a coding agent to create a proposal from the issue, for example in
Claude Code:

```
/opsx:propose Issue #42
```

The agent follows [AGENTS.md](AGENTS.md). It creates `openspec/changes/gh-42-<summary>/`
containing:

- `proposal.md`: why, what changes, out of scope; starts with `Issue: #42`
- `specs/<capability>/spec.md`: requirements, each with WHEN/THEN scenarios that serve as acceptance criteria
- `design.md`: architectural implications, decisions and alternatives
- `tasks.md`: implementation checklist, each task with its verification

The agent opens a Pull Request containing only the proposal. Capabilities are named
`contracts/<name>` for contracts between components and `<component>/<name>` for one
component.

### 3–4. Review and approve

Maintainers review the proposal in the Pull Request like any other document: inline
comments, requested changes, revisions (`/opsx:update`). When the specification is
accepted, any maintainer adds the **`spec-approved`** label to the Pull Request. Agents
must not implement before the label is present, and do not add it themselves.

### 5. Implement

A maintainer asks the agent to continue on the same Pull Request:

```
/opsx:apply gh-42-<summary>
```

The agent works through `tasks.md`, adds or updates tests, and keeps implementation
commits separate from specification commits. It must not change approved requirements; if
one cannot be met, it stops and the specification goes back to review.

### 6. Verify

- **Automated:** the `OpenSpec validate` workflow runs `openspec validate --all --strict`
  on every Pull Request touching `openspec/`. It checks the structure of artifacts, for
  example that every requirement has a scenario, not whether the code is correct. A Pull
  Request which changes only `openspec/` runs nothing else. As soon as it also changes
  other files, `Build` runs as on any other Pull Request, and so does `K8s e2e`: the
  shards of the K8s end-to-end test that the changed paths select, each on a
  GitHub-hosted runner of its own. The label `e2e-all` runs every shard; the label
  `e2e-full` also runs `K8s tests`, every suite on one install on the self-hosted
  runner, which otherwise runs in the nightly. The label `ci-debug` makes a failed
  `Build` job open a tmate shell for debugging; without it a failed job ends at once.
- **Human review:** maintainers check that each spec scenario is met, that tests cover
  them as described in [Tests](#tests), and that security constraints hold. The Pull Request lists verification results
  per scenario.

### 7–8. Merge and archive

After merge, run `/opsx:archive gh-42-<summary>` (or `openspec archive`) in a follow-up
Pull Request. This merges the delta specs into `openspec/specs/`, which is the
authoritative description of the system, and moves the change to
`openspec/changes/archive/`, preserving its history.

### When the issue closes

The issue stays open until its last change is archived, so a forgotten archive stays
visible:

- Commits and Pull Requests which propose or implement a change use `Refs #42`, never a
  closing keyword.
- The commit archiving the issue's last change contains `Closes #42`.
- If another change for the issue is open or planned, the archive commit uses `Refs #42`.

## Documentation

The project manual is published at <https://industryfusion.github.io/DigitalTwin/>, one version per
release. It is built from the Markdown in this repository and XANA's, in the order of
[`mkdocs.yml`](mkdocs.yml): a page stays next to the code it describes.

- Whoever changes behaviour updates the page that describes it, in the same Pull Request.
  Reviews check it.
- A new page goes into a chapter of `mkdocs.yml`, or is left out there on purpose.
- Build it locally with `pip install -r docs/requirements.txt` and `docs/build.sh` (or
  `docs/build.sh serve`). The build fails on a page in no chapter and on a link to a missing page
  or anchor, and so does the check of a Pull Request that changes documentation.
- DigitalTwin is released first, XANA later: every XANA release tag carries
  `docs/digitaltwin-release`, naming the DigitalTwin release (`v<number>(.<number>)*`) it needs.
- A release publishes its own version of the manual. Its XANA chapter shows the newest XANA
  release at that time (the highest `v*` tag that is no release candidate) whose declared
  DigitalTwin release is not newer than the version; a release candidate such as `v1.1.0-rc1`
  counts as `v1.1.0`. A XANA release without a valid declaration is skipped with a note. Without
  any, the chapter shows XANA's `main`, with a banner on every XANA page. The footer of every
  page names the XANA reference and the DigitalTwin release it declares, and `xana.json` next to
  the version's pages records both. A release candidate is published as a version of its own and
  never becomes the default.
- A daily run of the manual's workflow rebuilds DigitalTwin's latest release, from its own tag
  and under the same version, once XANA has a newer release than the one recorded that doesn't
  need a newer DigitalTwin. Release candidates of XANA trigger nothing; a manual start of the
  workflow can force the rebuild.
- A risk accepted for 1.0: DigitalTwin's `mkdocs.yml` names XANA's pages in its navigation, so a
  paired XANA reference that lacks one of them fails the strict build of that version. A failed
  manual build never blocks the DigitalTwin release; its images are built by other workflows.
  Before anything else, the daily run builds DigitalTwin's newest release (its highest release
  tag) when it has no version on GitHub Pages yet, and fails while the build still fails, so it
  retries every day until the manual builds (or a newer release is published, which wins).
  Release candidates and older releases are not retried. The lasting fix, XANA owning its
  chapter's navigation, is planned for 1.1.
- `docs/xana-release` is empty. A XANA tag written there pins that version's XANA chapter to it,
  and the daily run leaves the version alone; a pinned release that needs a newer DigitalTwin
  fails the build.

## Conventions

- **Change ID:** `gh-<issue>-<kebab-summary>`.
- **Proposal:** `Issue: #<number>` as its first line.
- **Pull Request:** names the change ID and references the issue (template provided).
- **Licence header:** new source files start with the Apache-2.0 header of the
  IndustryFusion Foundation, in that file type's comment style.

## Working locally (optional)

Only maintainers or members driving an agent need OpenSpec locally, and no component
needs it to build or run:

```bash
npm install -g @fission-ai/openspec   # needs Node.js 22.12 or newer; or use a release binary
openspec list            # in-flight changes
openspec list --specs    # approved capabilities
openspec validate --all --strict
```

## Supported agents

All agents read [AGENTS.md](AGENTS.md). Claude Code is the starting point and has native
OpenSpec skills and `/opsx:*` commands in `.claude/`. To add native support for another
agent, run for example:

```bash
openspec init --tools cursor,github-copilot,codex
```

and commit the generated files. `openspec init --help` lists all tool IDs.

Only files generated by OpenSpec and officially maintained skills are tracked in these
directories. Do not edit generated files, because `openspec update` overwrites them;
project rules for an OpenSpec operation go into `operations` in `openspec/config.yaml`.
Keep personal skills outside the repository, in `~/.claude/skills/`.

## Current limitations

- Proposal creation, implementation and archiving are started manually by a maintainer; nothing runs automatically from issues.
- Who may add `spec-approved` is not enforced (`CODEOWNERS` and branch protection are open decisions).
- The rule for closing the issue is advisory for agents and is not checked by CI. If an issue stays open by mistake, a maintainer closes it.
- CI checks artifact structure only. Functional correctness and security require human review.
