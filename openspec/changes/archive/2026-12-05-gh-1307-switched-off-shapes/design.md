# Design

## Context

`sh:deactivated true` reaches the shapes of a package in two ways. A package
built on components declares an override with `deactivate: true` in
`kms.yaml`, and `semforge assemble` and the editor's effective copy of the
component write `sh:deactivated true` into that copy. Or a shapes file says it
itself: the package's own, or a component's own file. Validation (pySHACL)
and shacl2flink skip such shapes.

The editor's views are built from the Turtle text and from the shapes graph.
Their rows name the node shape by its IRI (`shape`, `iri`) and the property
shape by the chain of `sh:path` tokens as written (`path`). Since the
components change (`semforge-sdk/components-editor`) every response passes
through one place on its way out, which marks the rows a component wrote with
`origin`.

## Decisions

### 1. One mark on the way out, from the shapes graph

The switched-off shapes are read once per loaded package from the shapes
graph: every subject with `sh:deactivated true`. A blank node is followed up
through `sh:property` (and `sh:sparql`, `sh:rule`) to its named node shape,
collecting the expanded path chain. Each is then matched with the package's
overrides (`deactivate: true`, shape and path expanded with the prefixes
`kms.yaml` names) to say which override switched it off; otherwise its
statement's file and line say where it is written.

The response is walked on its way out, beside the `origin` mark: a row whose
shape (and expanded path chain, or a prefix of it) is switched off gets
`switchedOff`. With nothing switched off, the walk is skipped.

Alternatives:
- *Each view builder computes it.* Seven builders, two summary forms and the
  disk cache of the views would all need it; one forgotten view shows a
  switched-off shape as active. The `origin` mark had the same choice and
  took the same answer.
- *Read it from the text blocks.* The tree builder already sees
  `sh:deactivated` on a property block, but not on a node shape, and not
  which override wrote it.

### 2. Switch on removes what switched it off

- Override: the request names the override's number and its target; the
  server re-reads `kms.yaml` and refuses when the entry at that number is not
  that deactivation any more (a view older than an edit of `kms.yaml`). It
  then removes the override the way `semforge override --drop` does.
- Own statement: `sh:deactivated true` is removed from the node shape or the
  property shape, through the text edit the editor uses for any parameter, and
  the file is verified as every edit is.
- `deactivate: false` is not written: an override must say exactly one of
  value, remove or deactivate, so `deactivate: false` alone is refused by
  `kms.yaml`'s check, and removing the override says the same.
- A component's own statement: not offered. An override that switches on
  would be a new kind of override (a package format change) and is out of
  scope.

Alternative: *Switch on only from the Package view* (Remove override exists).
It leaves the author to find the override by its text, and does nothing for
an own statement.

### 3. Marker, not hiding

A switched-off row stays where it is, marked and its children dimmed, so an
author sees what exists and why it never fires. Hiding it would bring back
the question the issue asks.

### 4. Type page: switched off does not count

Rows of several shapes on one attribute are merged into an effective presence
and value. A switched-off contribution is kept in the list, marked, and left
out of the effective presence and value, as validation leaves it out.

Alternative: *count it, only mark it.* The page would then say that an
attribute is required when validation does not require it.

## Conflicts with existing specs

None. `semforge-sdk/components-editor` already lists and removes overrides in
the Package view; this change adds the marker and Switch on where the shape is
shown. The open change `gh-1300-opcua-rulesets` lets shacl2flink skip a
switched-off SPARQL rule; this change does not touch the files it changes.

## Risks

- Paths are matched as expanded IRIs. A complex path (a sequence, an inverse)
  is matched by its text as written; an override cannot name one, so only an
  own statement can switch it off.
- A stale view could switch on the wrong override: the number is checked
  against the target before anything is written.
