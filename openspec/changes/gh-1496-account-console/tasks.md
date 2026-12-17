# Tasks

## 1. Tests first

- [ ] 1.1 End-to-end tests in a browser's steps without a browser, as `test-keycloak-login-theme.bats` does, plus the account API: the password changes through the console's address and the new one signs in; the first sign-in, also without an email; email, name, second factor, deletion and ending sessions are refused at every door, also for `tenant-admin`'s kind of user without account roles; a device goes on; `xana-user-admin` still changes email and name. Verified: they fail on main.
- [ ] 1.2 A test that the console really opens: its page names the console's script, the token of `account-console` reads the account API with `200`, and the menu file has the two entries. Verified: it fails on main, whose page answers `200` with a notice.
- [ ] 1.3 Chart unit tests: the import's two account clients, default role, profile and actions, without and with `secondFactors`; a wrong name fails the rendering; other values of the profile are kept by the Job, run with a stand-in for `kcadm.sh`. Verified: they fail on main's chart.
- [ ] 1.4 Extend the upgrade test: a realm with Keycloak's defaults and an attribute of its own; the Job twice. Verified: it fails before 2.3.

## 2. Implementation

- [ ] 2.1 The account theme on `keycloak.v3`, a light logo, the menu file; the old stylesheet and images go. Verified: 1.2, and a search finds no use of them.
- [ ] 2.2 The realm import. Verified: 1.1 and 1.3.
- [ ] 2.3 The Job, with the check at its end. Verified: 1.4; a run on a real Keycloak 26.8.3, twice.
- [ ] 2.4 `helm/README.md`. Verified: the first sign-in is followed as written.

## 3. Verification

- [ ] 3.1 The console in a real browser: menu, logo, password change, first sign-in. Verified: screenshots are looked at.
- [ ] 3.2 A look by the maintainer on a local cluster, if they want one. Verified: the outcome is recorded.
- [ ] 3.3 One passing check per scenario. Verified: a list in this file.
