# Tasks

## 1. Tests first

- [x] 1.1 End-to-end tests in a browser's steps without a browser, as `test-keycloak-login-theme.bats` does, plus the account API: the password changes through the console's address and the new one signs in; the first sign-in, also without an email; email, name, second factor, deletion and ending sessions are refused at every door, also for `tenant-admin`'s kind of user without account roles; a device goes on; `xana-user-admin` still changes email and name. Verified: they fail on main.
- [x] 1.2 A test that the console really opens: its page names the console's script, the token of `account-console` reads the account API with `200`, and the menu file has the two entries. Verified: it fails on main, whose page answers `200` with a notice.
- [x] 1.3 Chart unit tests: the import's two account clients, default role, profile and actions, without and with `secondFactors`; a wrong name fails the rendering; other values of the profile are kept by the Job, run with a stand-in for `kcadm.sh`. Verified: they fail on main's chart.
- [x] 1.4 Extend the upgrade test: a realm with Keycloak's defaults and an attribute of its own; the Job twice. Verified: it fails before 2.3. Result: the shard `broker` of run 50119310160 passed with the realm upgrade tests, 238 in all; the workflow `Keycloak upgrade test` passed on a realm that really went from 25 to 26.

## 2. Implementation

- [x] 2.1 The account theme on `keycloak.v3`, a light logo, the menu file; the old stylesheet and images go. Verified: 1.2, and a search finds no use of them.
- [x] 2.2 The realm import. Verified: 1.1 and 1.3.
- [x] 2.3 The Job, with the check at its end. Verified: 1.4; a run on a real Keycloak 26.8.3, twice.
- [x] 2.4 `helm/README.md`. Verified: the first sign-in is followed as written.

## 3. Verification

- [x] 3.1 The console in a real browser: menu, logo, password change, first sign-in. Verified: screenshots are looked at.
- [x] 3.2 A look by the maintainer on a local cluster, if they want one. Verified: the outcome is recorded. Result: nobody asked for one before the merge.
- [x] 3.3 One passing check per scenario. Verified: a list in this file.

| Scenario | Check that passed |
|---|---|
| Changing the password | e2e: a user changes the password through the console; the old one no longer signs in, a machine stays signed in |
| The first sign-in | e2e: the first sign-in with a one-time password leads through a new one to the console, also without an e-mail |
| Devices stay signed in | e2e: a user changes the password through the console; the old one no longer signs in, a machine stays signed in |
| Name and email are read-only | e2e: a user changes neither e-mail nor name: not through the account API, not with a sign-in address |
| No second factor and no deletion | e2e: no sign-in address sets up a second factor, links an account or deletes it |
| The default | unit: by default the import allows no second factor, no passkey, no linked account and no deletion |
| One-time codes are allowed | e2e: an installation that lists one-time codes: after its upgrade a user sets one up and no passkey, and a later upgrade without it takes the way away |
| Ending all sessions | e2e: the console's token ends no session, also of a user who holds manage-account; a new user's token of another client ends no session either |
| XANA's client changes a user | e2e: xana-user-admin still changes a user's e-mail, name and password |
| Upgrading a realm with an attribute of its own | e2e: the upgrade leaves users only their password to change, and keeps the installation's own attribute; a second run changes nothing |
| Following the README | by hand: the first sign-in, followed as written (2.4) |
