# Design: Keycloak 26, `sub` in every token and bounded offline tokens

## Context

`helm/env.sh` pins the operator (`KEYCLOAK_VERSION=25.0.0`), `Keycloak/Dockerfile` the server
image the platform builds with its themes and script mappers. `helm/charts/keycloak` holds the
`Keycloak` and `KeycloakRealmImport` resources and three Jobs. The import creates a realm once;
an existing realm is changed only by the post-upgrade Job `keycloak-xana-identity`. The database
is PostgreSQL 14, which Keycloak 26.8 supports.

### Measured

On 2026-12-16 in Docker, without a cluster: the platform's image built for 25.0.0 and for 26.8.3,
PostgreSQL 14, and the realm import as the chart renders it. Keycloak 26.8.3 was started on a
database of 25.0.0 and on an empty one.

| What | Result on 26.8.3 |
|---|---|
| Image build (themes, script mappers, `scripts`) | builds unchanged |
| Migration of the small test database | about 10 s; users, passwords, roles, clients kept |
| Offline tokens issued by 25 | are refreshed |
| Device onboarding, renewal, refusal of a foreign session | as on 25 |
| Today's options as the operator passes them | server starts with a warning; issuer behind an `https` ingress is `http://…` (25: `https://…`) |
| The same with `proxy-headers=xforwarded` | issuers as on 25, inside and outside the cluster |
| `sub` in tokens of password sign-ins | missing on new and upgraded realm; present with the scope `basic` |
| Admin API with `xana-user-admin` | `401`; with the scope `kc-admin-api` every look-up XANA makes works, `ui-ext/available-roles` included |
| Import that names `kc-admin-api` only at the client | name ignored with a warning; works when the import also declares the scope |
| The three Jobs of the chart | succeed; `keycloak-xana-identity` also when repeated |
| Theme `fusion` | `node_modules/patternfly/dist/…` is `404`; `vendor/patternfly-v3/…` is `200` |
| Theme `xana`, sign-in page | every resource `200`, form ids as before |
| 25.0.0 on the migrated database | starts and signs in, but writes offline client sessions without `REALM_ID` (8 of 28 rows) |
| 25.0.0 on a restored dump | works |
| Without the features `token-exchange` and `admin-fine-grained-authz` | every client's token and the device flow work, on a new and an upgraded realm |
| Offline maximum | counts from the sign-in, a refresh does not extend it; switching it on ends older sessions at once; a client can only be shorter than the realm. 25.0.0 behaves the same |

Not measured: the operator itself, an ingress, the other pages of the themes, XANA against 26.
The end-to-end tests and one window on a local cluster cover these (decision 9).

## Goals / Non-Goals

**Goals:** a supported Keycloak; an upgrade that keeps users, passwords, roles, clients and
device sign-ins; a tested way back; `sub` everywhere; no offline token without an end.

**Non-Goals:** high availability or an upgrade without interruption; new sign-in features; moving
the database to a newer PostgreSQL.

## Decisions

### 1. Pin 26.8.3 for server and operator

26.8.3 of 2026-12-15 is the newest release, and Keycloak fixes security problems only in its
newest line. If a newer 26.8 patch is out when the implementation is finished, that one is taken
and the measurements are repeated by the tests.

*Alternative: 26.7.5 or 26.6.x.* Both would avoid the admin API's new audience check (26.8.2), but
they get no more fixes, and the check would hit the next upgrade.

### 2. `proxy.headers: xforwarded`, and the host name stays a name

`hostname.hostname` keeps the domain name, so the issuer's scheme follows the ingress as today.

*Alternative: the full URL as host name.* Every issuer would then be equal, also for tokens
fetched inside the cluster, whose issuer today has the service's port. That is cleaner, but it
changes an issuer consumers may check. It can be a change of its own.

*Alternative: leave the options.* The server starts and looks healthy, and an `https`
installation refuses every token.

### 3. The scope `basic` for every client, not a mapper per client

The import declares `basic` as Keycloak does (mapper `oidc-sub-mapper`), makes it the realm's
default for new clients and names it at each client. The Job creates it if missing and assigns it
to every client of the realm that issues tokens and has no `sub` mapper. `xana-operator` keeps its
own mapper. A client's own settings are otherwise not touched.

The import cannot reach the clients Keycloak creates for itself in a new realm (`account`,
`account-console`, `security-admin-console`); they stay as Keycloak makes them. The Job does give them
the scope.

*Alternative: a mapper in each client.* It must be repeated for each new client, and a forgotten
one is as silent as today.

### 4. `kc-admin-api` for `xana-user-admin`, declared in the import

The import declares the scope exactly as Keycloak 26.8.3 creates it, because a reference alone is
ignored. The Job assigns it on an existing realm. The client keeps `manage-users` as its only role;
the scope makes a token acceptable to the admin API and grants nothing.

*Alternative: switch the check off* (`spi-admin--audience-check-enabled=false`). Keycloak
discourages it, and it would weaken the check for every client.

### 5. Operators first, then the chart; a dump before both

Order for an existing installation: dump Keycloak's database; run `install_operators.sh`; upgrade
the chart, whose Job then adjusts the realm; check. The operator by default stops the old server
before it starts a new image, which 26 needs: its notes forbid running beside an older version.

The database also holds other services' databases, and the platform's S3 backups restore all of
them. So a script `helm/keycloak-db.sh` dumps and restores Keycloak's database alone. A restore
stops Keycloak first and refuses to run while a Keycloak pod exists. Users, sessions and changes
made after the dump are lost.

The resource definitions of 26 stay in the cluster on the way back. They store `v2beta1`, and
Kubernetes refuses a definition that drops a stored version, so those of 25.0.0 cannot be applied
over them. They still serve `v2alpha1`, which the operator of 25.0.0 uses. This is read from the
definitions, not measured; the upgrade test proves it (decision 9).

*Alternative: rely on 25 running on the migrated database.* It starts, which makes it dangerous
(see "Measured").

*Alternative: a Job that dumps before each upgrade.* It needs storage the platform does not
promise, and a dump of all password hashes would lie in the cluster without anyone asking.

### 6. Offline tokens: 365 days for devices, 30 days for all others

Values under `keycloak.realmSecurity.offlineSessions`: `idleTimeout` 2592000,
`deviceMaxLifespan` 31536000, `maxLifespan` 2592000. The realm's maximum is the device's, because
a client can only be shorter; the others carry the client attribute
`client.offline.session.max.lifespan`.

#1416 asks for a bound **and** for renewal without manual work. Keycloak cannot give both: the
maximum counts from the sign-in, and no refresh extends it. So within its 365 days a device renews
by itself, and once a year a person onboards it again. To make that no surprise, the agent warns
from 30 days before the end. Keycloak names in `refresh_expires_in` the nearer of two ends: the idle
limit, which every refresh moves on, and the maximum, which stays. So the agent takes an end that
did not move between two refreshes for the end of the sign-in.

*Alternative: 10 years for devices.* No manual work in practice, and no bound in practice either.

*Alternative: devices sign in with a key of their own* (client certificate or signed JWT). It
would end offline tokens on devices and is the real solution, but it is a new onboarding and not
feasible before 1.0. It is #1488.

### 7. No rotation of refresh tokens

Keycloak can refuse a refresh token that was used once, but only for the whole realm. A device that
loses the answer to one refresh, such as on a bad network, would be locked out until a person
onboards it again. The interactive client `xana-operator` is bounded to 24 hours already.

### 8. The features `token-exchange` and `admin-fine-grained-authz` go

A search of IndustryFusion's repositories finds no code that exchanges a token; only the
wiki's Postman collection lists its parameters, switched off. The import carries exchange permissions for the client
`device`, from an onboarding the platform no longer uses: today a device is onboarded by refreshing
a token. Both features are deprecated in 26, and without a version the second name means another
feature (version 2) than in 25. Measured with `scripts` alone, which the device mappers need: every
client gets its token and a device is onboarded and renews, on a new and on an upgraded realm. The
permissions stay in the import, unused. An installation that needs the old exchange names
`token-exchange:v1` and `admin-fine-grained-authz:v1`.

*Alternative: keep both with their version.* It keeps two deprecated interfaces open that no known
component calls.

### 9. Two implementation pull requests, one upgrade test

1. `sub` and the offline limits (#1409, #1416). They work on 25.0.0 too, so they do not wait for
   the upgrade.
2. Keycloak 26 (#1410), with `kc-admin-api`, which 25 does not know.

If the second one misses the freeze, the first still closes two of the three issues.

CI proves a new installation with every end-to-end shard, and the upgrade with a new test: it
installs 25.0.0 with the chart of the commit before, signs in users and a device, upgrades
operator and chart, and checks them; then it restores the dump and signs in on 25.0.0 again. CI does
not prove XANA's pages, an `https` ingress or the time a large database needs. The first two are
checked by hand on a local cluster, with the maintainer's agreement.

### 10. Found on a cluster

The measurements above had no operator. The upgrade test found three things it does differently:

- The operator of 26 creates the Secret `keycloak-initial-admin` itself, unless the `Keycloak` resource
  names another one, and gives up at the one the chart owns. So the resource names a copy,
  `keycloak-bootstrap-admin`. On an existing platform `install_operators.sh keycloak` sets that up
  before it changes the operator; otherwise Keycloak would be gone until the chart is upgraded.
- It starts an image of one's own with `--optimized`, and Keycloak 26 then refuses the options that
  are not built into the image. `startOptimized: false` keeps the behaviour of 25: the server builds
  itself at each start.
- The operator of 25.0.0 crashes on a resource with `bootstrapAdmin`, so the way back removes it first.

Keycloak 26 also refuses every change of its client `realm-management`; the Job leaves it alone.

## Risks / Trade-offs

- [26.8.3 is one day old] → a newer patch is taken if there is one before the merge; the dump is the
  way back.
- [Devices signed in over a year ago stop at the upgrade] → the README's command lists them before;
  the limit is a value.
- [A client we do not know calls the admin API or exchanges tokens] → the README names both with the
  setting that brings them back.
- [The import resource is reconciled again by the new operator] → the import skips a realm that
  exists; the upgrade test checks that the realm is unchanged.
- [A large table of sessions migrates slowly] → Keycloak's notes give about 7,500 rows per second;
  the README names it.

## Decided by the maintainer

On 2026-12-16 (#1410):

- Offline tokens end 365 days after the sign-in for devices and 30 days after it for every other
  client (decision 6).
- The features `token-exchange` and `admin-fine-grained-authz` are switched off (decision 8).
