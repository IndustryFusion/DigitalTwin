# Design

## Context

`vscode/src/casepage.js` keeps one `CasePages`: one webview panel, which shows
the Main page or a test case page, whichever was opened last. The other modules
(bookmarks, delete, reveal, the copy and paste commands) and the end-to-end
tests reach it as `pages.case` and read its state (`page`, `panel`, `current`,
`landed`, `drawn`, …) or call `show`, `receive`, `render`, `refresh` and
`verdictsArrived`.

## Goals / Non-Goals

**Goals:** the Main page and a test case page open at the same time; every
existing caller keeps working unchanged.

**Non-Goals:** several test case pages at once (a second test case still
replaces the first); a panel per entity type or shape page; restoring the
panels after a window reload.

## Decisions

### D1 Two CasePages behind one object
`EntityPages` holds two `CasePages`, `main` and `cases`, each with its own
panel, and stands where the single `CasePages` stood (`pages.case`). `show`
routes by the case file: the Main model to `main`, any test case to `cases`.
*Alternative:* one `CasePages` with a map of panels; rejected, every method
reads `this.panel` and `this.current`, and would need the panel passed in.

### D2 The page in front answers
The state and the methods a caller uses on "the page" go to the one whose panel
is active; when neither or both are, to the one shown last. That is the page a
command from the keyboard or the page's own webview is about. `refresh` and
`verdictsArrived` go to both, so the page behind is current when it comes to
the front.

### D3 Deleting a test case closes the test case panel
`casedelete.js` closes `pages.case.cases` when the deleted case is the one it
shows, and leaves the Main page's panel alone.

## Risks / Trade-offs

- [A caller reads a state `EntityPages` does not forward] → every field a
  `CasePages` sets is forwarded, and a unit test reads one through it.
- [Two pages, two redraws on a change] → each page redraws only while visible;
  a hidden one redraws when shown (`staleWhileHidden`, as before).
