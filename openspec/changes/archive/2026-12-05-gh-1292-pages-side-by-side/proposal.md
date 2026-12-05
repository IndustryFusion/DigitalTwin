# Proposal

Issue: #1292

## Why

The Main model page and a test case page share one panel: opening a test case
replaces the Main page, and opening the Main page replaces the test case.
Comparing a test case with the main model, or copying an entity from one into
the other, means switching back and forth, and each switch redraws the page and
loses where it was scrolled to.

## What Changes

- **A panel each**: the Main page and the test case page are two panels, so
  both stay open beside each other (two tabs of one editor group, or split).
- **Opening one keeps the other**: opening the Main page again does not close
  the test case, and the other way round.
- **The page in front answers**: what the extension asks of the page (an edit,
  a paste, a reveal, a jump) goes to the page in front, else to the one shown
  last.
- **Both stay current**: a change to the package refreshes both, and the
  background verdicts reach both.
- **Deleting a test case closes its page only**: the Main page stays open.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `semforge-sdk/editor-layout`: a requirement on how the Main page and a test
  case page are placed.

## Impact

- `semantic-model/SemForge-SDK/vscode/src/casepage.js` (a panel for the Main
  page and one for the test case pages, behind the object the other modules
  already use), `vscode/src/casedelete.js` (closes the test case panel only).
- No change to the language server, the requests or the package.
