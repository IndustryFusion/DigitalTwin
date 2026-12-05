# Tasks

## 1. Two panels

- [x] 1.1 Add `EntityPages` in `vscode/src/casepage.js`: a `CasePages` for the Main page and one for the test cases, `show` routed by the case file, every state and `receive`/`render` on the page in front else the one shown last, `refresh`/`verdictsArrived` to both; verify "Both open", "Opened again" and "The page in front answers" with JS unit tests
- [x] 1.2 Close only the test case panel when its case is deleted (`vscode/src/casedelete.js`); verify "A deleted test case"

## 2. Checks

- [x] 2.1 A VS Code end-to-end test (`semforge-e2e`): the Main page and a test case open in two tabs, the one in front answers, opening the Main page again keeps the test case, deleting the test case closes its page and leaves the Main page
- [x] 2.2 The whole VS Code end-to-end suite passes (every caller of the page works with two panels)
- [x] 2.3 Coverage above 80 % of the changed JavaScript, stated in the PR
