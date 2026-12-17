# Tasks

## 1. `sub` and the offline limits (first pull request, #1409 and #1416)

- [x] 1.1 Chart unit tests: the import declares `basic` with the `sub` mapper, makes it the realm's default and names it at every client but `realm-management` and `xana-operator`; it sets the offline limits of the realm and the client attribute of every other client with `offline_access`; other values reach the import and the Job. Verified: they fail on main's chart.
- [x] 1.2 End-to-end tests in `test/bats/test-keycloak`: `sub` in tokens of `scorpio`, `device` (onboarded and renewed), `alerta-ui` and a client made by hand; an offline token of a dedicated client past a short maximum is refused, a device renews within its own. Verified: the `sub` tests fail on main.
- [x] 1.3 Extend the upgrade test: the Job adds the scope and the limits, keeps every other setting, and a second run changes nothing. Verified: it fails before 1.5.
- [x] 1.4 Values `keycloak.realmSecurity.offlineSessions` and the realm import. Verified: 1.1.
- [x] 1.5 The Job `keycloak-xana-identity`. Verified: 1.3.
- [x] 1.6 The agent keeps the end of its sign-in and warns from 30 days before. Verified: unit tests on both sides of the 30 days.
- [x] 1.7 `helm/README.md` and `NgsildAgent/README.md`: the limits, the command that lists the sign-ins of every client older than its limit, onboarding again. Verified: the command is run against a realm with one older and one younger session.

## 2. Keycloak 26 (second pull request, #1410)

- [x] 2.1 An upgrade test in CI: install 25.0.0 with the chart before this pull request, sign in users and a device, dump, upgrade operators and chart, check after the operators' step that Keycloak still serves with the old `Keycloak` resource, and at the end every scenario of "keeps users, clients and device sign-ins"; restore with the operator of 25.0.0 on the resource definitions of 26 and check the way back. Verified: it runs on a hosted runner; it failed until the points of design decision 10 were solved.
- [x] 2.2 Check if a newer 26.8 patch is out, read its notes, and pin it in `helm/env.sh` and `Keycloak/Dockerfile`; a unit test compares the two. Verified: the test fails with two different versions.
- [x] 2.3 The `Keycloak` resource: `proxy.headers`, without the removed options and the two features. Verified: unit test on the rendering; an end-to-end test reads the issuer with forwarded `http`, `https` and a forged host.
- [x] 2.4 `kc-admin-api` in the import (scope and client) and in the Job. Verified: the existing tests of XANA's user management pass on a new and an upgraded realm; a `scorpio` token is refused with `401`.
- [x] 2.5 Operator installation, removal and airgap files with all resource definitions of 26.8; `v2beta1` for both resources. Verified: the script installs and removes them on a test cluster; a unit test compares the online and offline lists.
- [x] 2.6 The theme `fusion` uses `vendor/patternfly-v3`; the theme tests fetch every resource a page names. Verified: the test fails on the old path.
- [x] 2.7 `helm/keycloak-db.sh` with `dump` and `restore`; the dump holds password hashes and client secrets, so only its owner can read it. Verified: 2.1, and unit tests for its refusals and the file's mode.
- [x] 2.8 `helm/README.md`: the upgrade, the way back, where to keep the dump and when to delete it, own clients of the admin API, the removed features. Verified: a reviewer follows it on a local cluster.

## 3. Verification

- [x] 3.1 Every end-to-end shard passes on a new installation with 26.8. Verified: the run is linked in the pull request.
- [x] 3.2 On a local cluster, after the maintainer's agreement, with a baseline before and a restore after: the upgrade by the README, sign-in to XANA, its Users area, every page of both themes as screenshots, Alerta, an `https` ingress, a device renewing across the upgrade. Verified: the outcome is recorded per item.
- [x] 3.3 Check every scenario of the specs against the result. Verified: one passing check per scenario.
- [x] 3.4 File an issue for a device sign-in with a key of its own (design, decision 6). Verified: #1488 names this change.

## 4. Results

### 4.1 The local cluster, 2026-12-17 (task 3.2)

A platform in use, upgraded from 25.0.0 to 26.8.3 by `helm/README.md`, with a baseline before. The
maintainer looked at it too and accepted it. It stayed on 26 by the maintainer's decision, so nothing
was restored; the way back was run in the upgrade workflow and not on this cluster.

| Item | Result |
|---|---|
| The upgrade by the README | about 7 minutes; Keycloak away for about 70 seconds, in two parts; five gaps in the README closed |
| Users, role mappings, clients, Secrets | as in the baseline, but for *Full scope allowed* at Keycloak's own `admin-cli` and `security-admin-console` (its own migration) |
| Offline sessions | 7,214, none older than the new limits |
| XANA | sign-in, wrong password, one-time password; in the Users area create, give a role, disable, delete |
| Sign-in pages | `xana`: sign-in, wrong password, new password, error, sign-out; `fusion`: sign-in and error. The other pages of `fusion` were not looked at by eye |
| Alerta | sign-in works |
| `https` ingress | issuer `https://keycloak.local/auth/realms/iff` |
| A device | onboarded before, renewed its token under the new operator and after the upgrade |
| Dump script | two faults found and fixed (a large dump, a dump with the schema `public`) |
| Found beside | Keycloak's account console shows only a notice, also on 25.0.0: #1496 |

### 4.2 The scenarios (task 3.3)

"e2e" is the K8s e2e run of #1494 on a new platform with 26.8.3, "upgrade" the workflow `Keycloak
upgrade test`, "cluster" section 4.1, "unit" the tests in `test/bats-unit` and `NgsildAgent/test`.

| Scenario | Check |
|---|---|
| Server and operator have the same version | unit; upgrade reads the server's version |
| An offline installation has everything | Keycloak's files prepared as `prepare-airgap.bash` does, installed with `OFFLINE=true` against a stand-in for `kubectl`: definitions from local files, images from the local registry, no internet address. Not run on a cluster |
| An https installation | e2e; cluster |
| A forged host is ignored | e2e |
| A user signs in as before | upgrade; cluster |
| A device goes on | upgrade; cluster |
| Every client works | upgrade and cluster for the clients with a Secret; e2e for the components that use them |
| Going back to the previous version | upgrade |
| A restore under a running server | upgrade; unit |
| Other databases are left alone | upgrade |
| The sign-in pages load completely | e2e |
| Listing the sign-ins the limits end | `list-offline-sessions.sh` run on 25.0.0 with older and younger sessions, and on the cluster |
| A new platform has the session limits | e2e; unit |
| An idle session cannot be refreshed | e2e |
| A device keeps an offline token | e2e |
| A device renews its token within the limit | e2e; upgrade |
| A device past its limit | e2e with a client of a 20-second maximum; measured with the client `device` on 25.0.0 and 26.8.3 |
| A tool's offline token is shorter | e2e |
| An upgrade ends what is too old | measured on 25.0.0 and 26.8.3: setting the maximum ends an older session at once; a younger one goes on (upgrade) |
| The end is near / The end is far | unit |
| Upgrading a platform without the clients, or whose `xana` lacks `Subscriber`; twice; a client that exists | e2e |
| Password sign-ins | e2e |
| A browser sign-in | e2e, with Keycloak's own preview of the client's token |
| A device's token | upgrade (renewed); measured on 26.8.3 (onboarded) |
| An installation's own client | e2e |
| XANA's user management on a new platform | e2e |
| XANA's user management after an upgrade | upgrade; cluster |
| A token for data is not one for administration | e2e |
