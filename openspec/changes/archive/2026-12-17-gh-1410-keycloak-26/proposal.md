# Proposal: Keycloak 26, `sub` in every token and bounded offline tokens

Issue: #1410

Also settles #1409 (no token names its user by `sub`) and #1416 (offline tokens have no
maximum lifespan).

## Why

The platform runs Keycloak 25.0.0 of June 2024, server and operator. That line gets no
security fixes any more, and release 1.0 is not to ship on it. Two gaps of the realm
belong to the same work: since Keycloak 25 no user's token carries `sub`, and an offline
token, which devices and tools get from a password sign-in, stays valid for as long as it
is used now and then.

The upgrade is not a change of one version number. Measured with the platform's own image,
realm import and upgrade Jobs on 25.0.0 and 26.8.3 (design, "Measured"):

- With today's chart, 26 starts without an error, but on an `https` installation it issues
  tokens whose issuer begins with `http`, so every component would refuse them.
- Since 26.8.2, Keycloak's admin API refuses XANA's client `xana-user-admin` with `401`,
  on new and on upgraded platforms: XANA's user management would stop.
- The login theme `fusion` loses two of its three stylesheets, whose path 26 renamed.
- `sub` does not come back by itself, neither on a new nor on an upgraded realm.
- 25.0.0 starts on a database that 26 has migrated, but then writes sessions that 26 does
  not find by realm. It looks like a way back and is none.

## What Changes

- Keycloak server and operator go from 25.0.0 to 26.8.3, pinned in one place each, for
  online and offline (airgap) installations.
- The `Keycloak` resource replaces the two removed options (`proxy`,
  `hostname-strict-https`) by `proxy.headers: xforwarded`. Issuers stay as they are.
- Every client of the realm whose tokens lack it gets the client scope `basic` with the
  `sub` mapper: in the realm import, and by the upgrade Job on an existing realm.
- `xana-user-admin` gets the client scope `kc-admin-api`, in the import and by the Job. It
  gets no further role.
- Offline tokens get a maximum lifespan, as Helm values: 365 days for the client `device`,
  30 days for every other client. The idle limit stays at 30 days.
- A device's agent warns in its log from 30 days before its sign-in ends.
- A script backs up Keycloak's database and restores it: the way back to 25.0.0.
- The server runs without the deprecated features `token-exchange` and
  `admin-fine-grained-authz`, which no known component uses.
- The theme `fusion` uses the new path. Both themes are checked on 26.
- `helm/README.md` describes the upgrade: its order, what survives, what ends, the way back.

Not part of this change: XANA's code (its calls were measured and work with the new scope),
moving `fullScopeAllowed` clients to explicit role scopes (Keycloak 26.8 logs a deprecation
warning for them), and renewing a device's sign-in without a person (design, decision 6).

## Capabilities

### New Capabilities

- `helm/keycloak-upgrade`: which Keycloak the platform runs, and what an upgrade keeps.

### Modified Capabilities

- `helm/keycloak-realm-security`: offline sessions get a maximum lifespan.
- `contracts/platform-identity`: every token names its user by id; XANA's client for user
  management reaches the admin API on Keycloak 26.

## Impact

- `Keycloak/Dockerfile`, `Keycloak/themes/theme/fusion`, `helm/env.sh`,
  `helm/install_operators.sh`, `helm/uninstall_operators.sh`, `helm/airgap-deployment/`,
  `helm/charts/keycloak`, `helm/values.yaml.gotmpl`, `NgsildAgent`, `test/bats*`,
  `helm/README.md`, `NgsildAgent/README.md`.
- Upgrading an installation: Keycloak is away for some minutes; nobody signs in or renews a
  token in that time. Access tokens live 5 minutes, so components may see refusals.
- Offline sessions older than the new maximum end with the upgrade. A device signed in more
  than 365 days ago must be onboarded again. The README gives the command that lists them.
- An installation's own clients that call Keycloak's admin API need the scope `kc-admin-api`;
  one that exchanges tokens must switch the old feature on again.
