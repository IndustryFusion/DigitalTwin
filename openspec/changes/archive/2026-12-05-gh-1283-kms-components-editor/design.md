# Design

## Context

`semforge-sdk/components` loads a package with components as the union of the
components' graphs and its own; the components are extracted read-only under
`.semforge/components/`, and a write into them is refused by the cooked edits.
The editor's views read the loaded package, so they already see the union, but
they do not know which part is whose: rows come from component files and own
files alike, and an IRI both describe appears once per document.

## Goals / Non-Goals

**Goals:** show the composed package; tell read-only from editable at a
glance; add to components the way RDF allows; manage components from the
editor; keep pages responsive on large packages.

**Non-Goals:** editing a component (it is replaced, never edited); nesting;
changing the package format or the SDK's commands.

## Decisions

### D1 Origin is decided by the server, once per response
Every response of a package with components passes one function
(`editor/composed.py`) that marks each row whose file lies under
`.semforge/components/` with `origin` (the component's name), and each row
whose IRI a component defines and the package's own files also describe with
`extended`. The views only read these marks. *Alternative:* each view working
out ownership itself; rejected, eight views would repeat the same rule and
drift apart.

### D2 Compose by IRI, keep each row's file
Trees and pages group rows by the IRI they describe (entity id, shape, class),
so a component's entity and the package's fragment of it are one node; each row
keeps the file it comes from, which decides whether it is editable. An
attribute row of the package's fragment is editable, the component's are not.

### D3 Additions go to the package's own files, as statements about the IRI
An addition to a component's IRI is written to the package's own role file as
a statement with that IRI as subject: a fragment with the entity's id in the
own model; `<shape> sh:sparql [...]` or `<shape> sh:property [...]` in the own
shapes, with the prefixes it needs; `rdfs:subClassOf` in the own knowledge.
A component's blank node (an attribute instance, an OPC UA property shape) has
no name outside the component's document, so nothing can be said about it
from another document; the editor offers no addition there and points to an
override for a different constraint value.

### D4 Read-only is dimmed, not hidden
A tree row cannot be styled directly; a row from a component gets a resource
URI of a scheme of its own (`semforge-readonly`), which a file decoration dims,
the way VS Code dims an ignored file. The tooltip says where the row comes from
and what is possible. Hide components removes such rows (a context key toggles
the title-bar action); composed rows stay, with the package's part only.

### D5 Package-wide views in worker threads
The language server serves requests on one thread. The slow package-wide
views (Shapes, Knowledge, health) are marked to run in pygls' thread pool, of
one worker; the
server keeps the event loop it was initialised on to send notifications from
those threads. One worker, because the views are pure Python: run side by side
they only take the interpreter from each other and from the request thread,
and a page was answered slower than with none (measured in the end-to-end
suite). One at a time, a page waits for at most the view being computed. The
trees a click reveals a row in (model, project, entity types, attributes) stay
on the request thread, in order with the clicks: queued on the worker behind
Shapes, a reveal waited for it. The
views read the loaded package and the caches, which are replaced, not mutated,
on a change.

### D6 The component commands use the SDK
The editor's component commands call `component_ops` (add, update with
`force`, `downgrade`, `switch`, remove, remove override) and `assemble`, so the
editor refuses and reports exactly what the CLI does; the update report is
shown as a document.

## Risks / Trade-offs

- [A view reading the package while a change reloads it] → the reload builds a
  new package and swaps it; a view in flight finishes on the old one and the
  next refresh shows the new.
- [Dimming hides that a row is clickable] → component rows still open their
  page and their file, read-only; only editing is not offered.
