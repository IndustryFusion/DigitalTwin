# Design: Platform roles and XANA's Keycloak clients for user management

## Context

The Keycloak chart (`helm/charts/keycloak`) creates the realm `iff` through a
`KeycloakRealmImport` (`keycloak-realm.yaml`). The import applies only when the realm is
created; on an installed platform nothing in it is applied again. `gh-1328-kms-deployer`
met the same limit and added `kms-deployer-client-job.yaml`, a post-upgrade hook Job that
creates one client through the admin API with the master realm's initial admin and
leaves an existing client alone. Its Secret (`kms-deployer-secret.yaml`) keeps its
value across upgrades with `lookup`, and the value comes from `helm/common.gotmpl`
(`randAlphaNum 32`).

What the realm has today:

- `Factory-Admin`, `Factory-Writer` and `Factory-Reader` are client roles on `scorpio`;
  `fuseki` has its own `Factory-Admin` and `Factory-Reader`. The import's list of realm
  roles is empty, so the "realm role `Factory-Admin`" in `gh-1328-kms-deployer`'s
  design does not exist; the `kms-deployer` client gets its role only through the
  `factory-admin` client scope's hard-coded role mapper.
- `kms-admin`, which XANA-AI-PDT checks for KMS deploy and undeploy, is not created
  anywhere in the chart.
- `realm_user` holds `scorpio`'s and `fuseki`'s `Factory-Admin` and `realm-management`'s
  `manage-users`.
- XANA's chart already looks for a Secret `keycloak-client-secret-xana` (`CLIENT_SECRET`)
  for `KEYCLOAK_SERVICE_CLIENT_SECRET`, and its README says the platform has no such
  client.

The XANA-AI-PDT changes `operator-sessions` and `tenant-user-management` rely on this
change: the first uses `xana` for automatic diagnostic runs, the second uses
`xana-user-admin` and the roles.

## Goals / Non-Goals

**Goals:**

- Every role an operator is given, or a component checks, exists by default on new and
  existing realms.
- Every platform has one superuser from the start, with a password only its first user
  knows after the first sign-in, and one ready-made user for each operator role.
- XANA signs operators in at Keycloak's login page, so that Keycloak's required
  actions, brute-force protection and session limits apply to them.
- XANA gets two clients, each with the least rights for its task.
- The upgrade of an existing platform adds identity objects and never changes them,
  except the security settings (decisions 9 and 17) and the role mappings of XANA's two
  service accounts (decision 5).
- The realm records security events, ends idle interactive sessions and slows down
  password guessing, with limits each installation may choose; on an upgrade these
  realm settings are set to the configured values (decision 9), the one thing the Job
  changes rather than adds.

**Non-Goals:**

- Several tenants per realm; e-mail invitations; fine-grained admin permissions.
- Changing the `factory-admin` client scope or its mapper.
- Removing `realm_user`'s `manage-users` (it stays; the installer's user is trusted).
- Removing `Tenant-Admin` from `realm_user` on an existing realm, or changing a user
  that exists.

## Decisions

### 1. One realm is one tenant

The broker's client sets `ifric_factory_id` and `ifric_company_id` as hard-coded claims
from Helm values, so a realm already is one factory. The superuser manages every human
user of the realm.

Alternatives: groups or Keycloak Organizations per tenant in one realm. That needs
per-user factory claims and group-scoped admin checks, a larger change that nothing
asks for yet.

### 2. `Tenant-Admin` is a realm role, held by `tenant-admin`

The role is about the realm, not about the broker's data, so it is a realm role and not
a client role on `scorpio`, whose roles the broker reads. It is not composite: no token
carries a data right because of it, and the broker, Fuseki and the MQTT bridge treat a
user who holds only `Tenant-Admin` as a user without roles. It is still as strong as
the roles it can give: through XANA a `Tenant-Admin` creates users with `Factory-Admin`,
`Factory-Reader` or `kms-admin`, and so can reach the data through a user it created.
XANA refuses changes to the `Tenant-Admin` holders themselves, the caller included
(decision 21), so a superuser does not give itself a data role through XANA. Only the
installer gives `Tenant-Admin`; XANA never does (its allowlist). Who holds it from the start is
decision 14: the user `tenant-admin`, not `realm_user`.

Alternatives: a client role on `scorpio` (mixes identity administration into the
broker's client); a composite including `Factory-Admin` (couples administering users
with changing data, which an auditor-style superuser should not need).

### 3. `kms-admin` is a realm role

XANA's `KMS_ADMIN_ROLE` defaults to `kms-admin` and is checked among realm and `scorpio`
client roles. A realm role keeps it apart from the broker's data roles. XANA's GUI
calls it "KMS deployer"; the Keycloak name stays `kms-admin` so that no XANA setting and
no role given by hand on an existing platform changes. A later rename would change
XANA's default and this contract together.

Alternative: a new name `KMS-deployer`, which breaks every hand-made assignment.

### 4. Two clients for XANA, not one

`xana` reads data for automatic runs and subscribes to it for live updates and machine
events (`scorpio` `Factory-Reader` and `Subscriber`, given to the service account
directly, and without the `factory-admin` client scope, whose mapper would give it
`Factory-Admin`; decision 7). `xana-user-admin` manages users with `realm-management`'s
`manage-users` alone (decision 20). The two duties get two secrets,
as `gh-1328-kms-deployer` argued against reusing the `ngsild-updates` secret: a leaked
read secret must not be able to create users, and Keycloak can tell the callers apart.

Keycloak refuses to map a `realm-management` role the caller does not hold, so
`xana-user-admin` cannot give `realm-admin`, `manage-realm`, `manage-clients`,
`view-clients`, `view-realm` or `impersonation`. What `manage-users` still allows, and
which guarantee comes from Keycloak, the Job or XANA, is decision 21.

Alternatives: one `xana` client with both duties (one secret fewer, mixed duties); the
superuser's own token against the admin API with `Tenant-Admin` as a composite of the
`realm-management` roles (no standing secret and Keycloak's admin events show the real
person, but any superuser could then bypass XANA's allowlist in Keycloak's console).

### 5. The import for new realms, one idempotent Job for existing ones

New realms get everything from the realm import: the two realm roles, the clients, their
service-account users with their roles (as `service-account-fuseki` is declared today),
and the default users and `tenant-admin` (decisions 13 and 14).

Existing realms get one post-upgrade hook Job, `keycloak-xana-identity`, written like
`keycloak-kms-deployer-client`: wait for Keycloak, take a master-realm admin token,
then for each item read the live realm through the admin API (never the rendered
`KeycloakRealmImport`, which can differ from a realm it did not create) and add only
what is missing: the realm roles `kms-admin` and
`Tenant-Admin`; `Factory-Admin` and `Factory-Reader` on `scorpio` and `fuseki`;
`Subscriber` on `scorpio`;
the default users and `tenant-admin` with their roles (decisions 13 and 14); each client
(with its secret from its Secret) and its service account's role mappings; `xana`'s audience mapper for
`mqtt-broker` (decision 8). An existing client keeps its
settings and secret, but its service account is given the roles it lacks, so that a run
that stopped after creating a client completes it on the retry. Adding a role mapping
the user holds already changes nothing, so the Job may run on every upgrade.

The service accounts of `xana` and `xana-user-admin` are the other exception to "only
adds" (decision 21): on every run the Job reads their role mappings and sets them
exactly. `xana`'s service account holds `scorpio`'s `Factory-Reader` and `Subscriber`
and no other client role; `xana-user-admin`'s holds `realm-management`'s
`manage-users` and no other client role; the realm roles of both are only Keycloak's
default role of the realm (`default-roles-<realm>`). Every other mapping, of any client
or realm role, is removed, and the Job logs one line per removed role
(`client xana-user-admin: service account lost <client>/<role>, which it must not hold`).
A group's roles, and its parent groups' roles, are its members' roles, so the Job also
removes both service accounts from every group and logs each
(`client xana: service account left group <path>, which it must not be in`). Then it
compares each service account's effective roles (`role-mappings/realm/composite` and
`role-mappings/clients/<client>/composite` for every client of the realm, which the
master realm's admin may list) with the closure of its expected roles and the default
role, computed from the roles' composites in Keycloak, and fails the run, naming each
difference, if they differ: after the removals nothing in Keycloak 25 should give them
another role, and the check makes sure nothing does (a membership or grant made while the
Job runs, or a source a later Keycloak adds).
A disabled service-account user is not enabled again, since an administrator may have
cut XANA off on purpose; the Job logs a warning. The Job
uses `kcadm.sh` from the platform's own Keycloak image, which has no `jq`; the
`curl` image of the KMS deployer's Job would need JSON parsing in shell for this many
lookups.

The realm's security settings (decisions 10 to 12) and the security settings of
`xana-operator` (decision 17) are the exception to "only adds": they are settings, not
objects, and the Job sets them to the configured values on every run (decision 9).

Alternatives: one Job per item (more hooks and more waiting); changing the realm import
to be applied on every upgrade (the operator cannot, and it would overwrite hand-made
changes); a Keycloak config tool (new dependency).

### 6. Secrets like the KMS deployer's

`keycloak-client-secret-xana` and `keycloak-client-secret-xana-user-admin`, keys
`CLIENT_ID` and `CLIENT_SECRET`, from `xanaClientSecret` and `xanaUserAdminClientSecret`
in `helm/common.gotmpl` (`randAlphaNum 32`), kept with `lookup` across upgrades and
labelled for backup. The client names are values (`keycloak.xana.client`,
`keycloak.xanaUserAdmin.client`) with the defaults above.

### 7. `xana` subscribes as `Subscriber`, not as `Factory-Admin`

XANA's live updates and machine events (XANA-AI-PDT change `operator-sessions`) run on
the `xana` client and create, renew and delete NGSI-LD subscriptions (CIM 009 clauses
5.8, 6.10 and 6.11). The broker fork allows creating, updating and deleting a
subscription only to `Factory-Admin` and `Subscriber`, and listing subscriptions to
`Factory-Admin` and `Factory-Reader`. Measured on k3d with a `xana` token that held only
`Factory-Reader`: reading entities and listing subscriptions answered `200`, creating a
subscription `403`, so neither feature could start.

`xana` therefore holds `scorpio`'s `Subscriber` next to `Factory-Reader`. The chart
creates `Subscriber` on `scorpio` (it is not in the import today) on new and existing
realms, and the Job gives it to `xana`'s service account also when the client exists,
so that a platform installed with the earlier `xana` is completed on its next upgrade.

Alternatives:

- `Factory-Admin` for `xana`: it would subscribe, but also create, change and delete
  entities; a leaked read secret would become a write secret. Rejected for least
  privilege.
- Letting `Factory-Reader` subscribe (a broker patch): a subscription makes the broker
  send the factory's data to any endpoint the subscriber names, which is more than
  reading it, and the broker keeps no owner of a subscription, so whoever may update or
  delete subscriptions may do so with anyone's. Every reader would get both rights.
  Keeping them in a role of their own leaves `Factory-Reader` users unable to subscribe.

`Subscriber` is a platform role rule, as `Factory-Admin` and `Factory-Reader` are, not
NGSI-LD; `contracts/context-broker` states it and stops listing `Subscriber` among the
roles the platform does not rely on.

### 8. `xana`'s tokens carry the audience `mqtt-broker`

XANA's live updates also connect to the platform's MQTT broker (EMQX) with a `xana`
token as the password (username `xana-explorer`). EMQX asks the MQTT bridge's auth
service (`KafkaBridge/lib/authService/authenticate.js`), whose Keycloak adapter is
configured for the client `mqtt-broker` with `verify-token-audience: true`: a token
whose `aud` does not contain `mqtt-broker` is refused ("Token decoding error").
Measured on k3d: a `xana` token has `aud` `["scorpio","account"]` and is refused; an
operator's token of the `scorpio` client has `["mqtt-broker","account"]`, because
`scorpio` has the protocol mapper `mqtt-broker-audience` (`oidc-audience-mapper`,
included client audience `mqtt-broker`, in the access token only).

`xana` gets the same mapper, in the realm import, and the Job adds it to an existing
`xana` that has no mapper of that name; it touches no other setting of the client. The
audience gives no new rights: the bridge treats a token with `scorpio`'s
`Factory-Reader` as a factory user and grants it its existing `_factory_reader` ACL,
the one an operator with `Factory-Reader` already gets through `scorpio`: subscribing
to the SparkplugB topics of its realm; a publish there is dropped.

Alternatives:

- Turning off `verify-token-audience` in the bridge: every token of the realm, for any
  client, would be accepted by the MQTT broker. Rejected.
- Adding the audience through a client scope given to `xana`: one more object to create
  and check on existing realms, for one client; the mapper on the client is what
  `scorpio` does.

### 9. The realm's security settings are values, set on every upgrade

The events, session limits and brute-force settings of decisions 10 to 12 are Helm
values under `keycloak.realmSecurity` (`events`, `sessions`, `bruteForce`) in
`helm/values.yaml.gotmpl`, each read with `.StateValues | get` and a default, as the
Flink settings are, so that an installation overrides one without repeating the others.
The realm import renders them for a new realm. For an existing realm, the Job
`keycloak-xana-identity` sets them with `kcadm.sh update realms/<realm>` (brute force,
sessions and the realm attribute `adminEventsExpiration`) and
`kcadm.sh update events/config` (events): `kcadm.sh update` reads the
live representation, changes the named fields and writes it back, so the realm's other
settings and its event listeners (`jboss-logging`) stay as they are. Setting a value
that is already set changes nothing, so the Job stays idempotent. The Job logs the
values it set; none of them is secret.

Unlike the roles and clients, these settings are *set*, also when an administrator
changed them by hand: the installation's values are where they are chosen, and a realm
that kept the 10-year sessions of earlier charts would otherwise never get the limits.
An administrator who wants other limits sets the values, not the admin console;
`helm/README.md` says so.

Alternatives: only adding the settings where they are at Keycloak's defaults (cannot
tell a default from a choice: the old chart's 10-year sessions are an explicit value);
a separate Job (one more wait for Keycloak and one more master-admin token for three
`kcadm` calls).

### 10. Security events: sign-ins and changes, not every refresh

User events are on (`eventsEnabled`), kept 30 days (`eventsExpiration` 2592000), with
the Keycloak 25 types `LOGIN`, `LOGIN_ERROR`, `LOGOUT`, `LOGOUT_ERROR`,
`CODE_TO_TOKEN_ERROR`, `REFRESH_TOKEN_ERROR`, `CLIENT_LOGIN_ERROR`, `UPDATE_PASSWORD`,
`UPDATE_PASSWORD_ERROR`, `RESET_PASSWORD`, `RESET_PASSWORD_ERROR`,
`SEND_RESET_PASSWORD`, `UPDATE_EMAIL`, `UPDATE_PROFILE`, `UPDATE_TOTP`, `REMOVE_TOTP`,
`EXECUTE_ACTIONS`, `IMPERSONATE` and `DELETE_ACCOUNT`. Keycloak 25 has no
`UPDATE_CREDENTIAL` or `REMOVE_CREDENTIAL` (read from the `EventType` enum of the
platform's Keycloak 25.0.0 image); naming an unknown type would fail the import.
Successful `REFRESH_TOKEN`, `CODE_TO_TOKEN` and `CLIENT_LOGIN` are left out: every
device refreshes its token every few minutes and every service account signs in as
often, which would fill the event table with routine traffic; their failures are in.

Administration events are on (`adminEventsEnabled`) with their details
(`adminEventsDetailsEnabled` true), and kept 30 days (the realm attribute
`adminEventsExpiration` 2592000, which Keycloak 25's `jpa` event store reads; without it
administration events are never deleted). Without details an event names only the
operation, the resource path, the administrator's client and user and its IP address;
a role mapping's event then does not say which role was given, which is the fact needed
to spot an escalation (decision 21). With details it carries the request's
representation. Measured on the throwaway Keycloak 25.0.0 of decision 20 with details
on:

| Operation | Representation in the admin event |
|---|---|
| `POST /users` with `credentials` (a temporary password) | the user without `credentials` |
| `PUT /users/{id}` with `credentials` | the user without `credentials` |
| `PUT /users/{id}/reset-password` | none |
| `POST /users/{id}/role-mappings/clients/{id}` | the roles given, by id and name |
| `POST /clients` and `PUT /clients/{id}` with a `secret` | the client without the secret |
| `POST /clients/{id}/client-secret` (regenerate) | the new secret, in clear |

No password reached an event. A regenerated client secret does: the admin console's
*Regenerate* button and `kcadm.sh create clients/<id>/client-secret` store it for the
retention, readable by whoever reads administration events. `helm/README.md` therefore
rotates a client secret by setting a chosen value on the client
(`kcadm.sh update clients/<id> -f -` with `{"secret": …}` from stdin), whose event holds
no secret, and warns against *Regenerate*. XANA's audit record logs each grant as well
(contract *XANA's user management records each grant*), for the requests
through XANA.

What the events hold and who reads them: a user event holds the time, type, client,
user id (when the user exists), IP address, session id and details; a `LOGIN_ERROR`
holds the attempted username also for a user that does not exist (measured: `details.username`
`no-such-person`, `error` `user_not_found`), so a password typed into the username field
is stored for 30 days. No event holds a password. Administration events hold the
administrator's realm, client, user id and IP address, and the representations above
(names and e-mail addresses of users). They are read through the admin API (`GET
/admin/realms/iff/events`, `/admin-events`) or the admin console by users of the realm
with `realm-management`'s `view-events` (part of `realm-admin`) and by the master realm's
administrators; `xana-user-admin` cannot (`403`, decision 21), nor can `realm_user`,
which holds `manage-users` only. The `jboss-logging` listener writes user events to
Keycloak's log as before; whoever reads the Keycloak pod's log reads them there.
`helm/README.md` states this.

Events are stored in Keycloak's database (the `jpa` event store), next to the existing
`jboss-logging` listener, which keeps logging them.

Alternatives: every event type (the refresh traffic above); no expiration (the tables
grow without bound); admin event details off and only XANA's audit naming the roles
given (a grant made with a leaked secret outside XANA would leave no trace of the role).

### 11. Interactive sessions end; offline sessions and service accounts do not

`ssoSessionIdleTimeout` becomes 8 hours (28800) and `ssoSessionMaxLifespan` 24 hours
(86400), instead of 10 years (315360000). Remember-me stays off (`rememberMe` false);
its timeouts (`ssoSessionIdleTimeoutRememberMe`, `ssoSessionMaxLifespanRememberMe`)
stay 0. Offline sessions are unchanged: `offlineSessionIdleTimeout` 30 days, no
maximum (`offlineSessionMaxLifespanEnabled` false).

Which tokens are offline tokens (verified in the code, not on a cluster):

- Keycloak 25 makes a refresh token an offline token when the client session's scopes
  contain the client scope `offline_access`, and those scopes include the client's
  default scopes, not only the requested `scope` parameter
  (`TokenManager.AccessTokenResponseBuilder.generateRefreshToken`, read from the
  image's `keycloak-services-25.0.0.jar`). The user must hold the realm role
  `offline_access`, which `defaultRoles` gives every user.
- Devices: `NgsildAgent/util/get-onboarding-token.sh` signs in once with a user's
  password (password grant, client `device`); `util/activate.sh` exchanges that
  refresh token for the device token (refresh grant with `orig_token` and the device
  headers), and `lib/CloudProxy.js` refreshes it with `grant_type=refresh_token` from
  then on, never with the password again. The client `device` has `offline_access` among
  its default scopes, so these refresh tokens are offline tokens: the SSO session
  limits do not end a device's session, `offlineSessionIdleTimeout` does, after 30
  days without a refresh, as before.
- `scorpio` and `alerta-ui` take their default scopes from
  `keycloak.alerta.defaultClientScopes`, which contains `offline_access`, and so do
  `ngsild-updates`, `fuseki`, `mqtt-broker` and `fusion-backend` in the import. A
  refresh token from a password or code grant on these clients is an offline token too.
- Service accounts (client credentials: `ngsild-updates` in the KafkaBridge,
  `kms-deployer`, `xana`, `xana-user-admin`, `fuseki`'s) get no refresh token
  (Keycloak's default for client credentials) and fetch a new token each time; an SSO
  session limit does not apply to them.
- No platform component uses a password grant with a refresh: the KafkaBridge
  (`ngsildUpdates.js`) and the KMS deployer (`broker.py`) use client credentials;
  `keycloak-scorpio-mappers-job.yaml`, `kms-deployer-client-job.yaml` and
  `keycloak-xana-identity` use a password grant of the master realm's admin, whose
  realm this change does not touch, and no refresh; the shacl2flink tools
  `ttl_test.py` and `loadgen.py` repeat the password grant of `realm_user` before
  each token expires, without a refresh.

What the limits therefore end: sessions bound to Keycloak's browser sign-in cookie
(the account console and the admin console for users of `iff`, Alerta's OIDC sign-in,
and XANA's operators when XANA signs them in through Keycloak's login page), and
refresh tokens of clients without `offline_access` among their default scopes (for
example `account-console`). Alerta issues its own token after the OIDC sign-in
(`AUTH_PROVIDER` `openid`) with its own lifetime, which the chart does not set; a
signed-in Alerta user is asked for the password again at the next Alerta sign-in after
the Keycloak session ended. Whether XANA's operator sessions hold an offline refresh
token depends on the client and scopes XANA uses; the XANA-AI-PDT change
`operator-sessions` has to state which, since with an offline token they are not ended
after 8 hours.

Alternatives: shorter limits (operators of a shift would sign in more than once a
shift); keeping 10 years (a stolen browser session never expires); remember-me (a
second, longer session class to explain and to limit).

### 12. Brute-force protection with temporary lockouts only

`bruteForceProtected` true, `permanentLockout` false, `maxTemporaryLockouts` 0,
`failureFactor` 10, `waitIncrementSeconds` 60, `maxFailureWaitSeconds` 900,
`maxDeltaTimeSeconds` 43200, `quickLoginCheckMilliSeconds` 1000 and
`minimumQuickLoginWaitSeconds` 60 (Keycloak's defaults for the last two).
`maxTemporaryLockouts` is a field of Keycloak 25's realm representation (measured:
default 0, settable through the admin API). With `permanentLockout` false it has no
effect; it is pinned so that an installation that switches to permanent lockout knows
what it gets: with 0 the first lockout is permanent, with `n` the user is locked
temporarily `n` times and then permanently. `helm/README.md` says so. After 10 failures within 12 hours, Keycloak refuses every
sign-in of the user, also with the right password, for 60 seconds, longer with further
failures, up to 15 minutes; two failures less than a second apart lock it for 60
seconds. A permanent lockout would disable the user until an administrator acts.

The trade-off is a denial of service: anyone who knows a username can keep that user
locked out for up to `maxFailureWaitSeconds` at a time, by sending wrong passwords to
the token endpoint of a client with direct access grants (`scorpio`, `device`). The
lockout stays temporary so that such an attack ends by itself, and a short maximum wait
keeps it short; the alternative, no protection, lets anyone guess passwords at the
speed of the token endpoint.

Accounts that sign in with a password in the realm `iff`, and could be locked by
repeated wrong passwords:

- the users whose passwords devices are onboarded with (`get-onboarding-token.sh`,
  one password grant per onboarding, run by a person). After onboarding a device uses
  only its refresh token; a failed refresh is no failed sign-in and counts nothing.
  The agent never retries the password by itself, so a misconfigured device does not
  lock its user; a script that onboards in a loop with a wrong password would;
- `realm_user`, the installer's user, which the end-to-end tests, the shacl2flink tools
  and many manual steps use with the password from its Secret;
- operators and users created in XANA or by hand, signing in through Keycloak's login
  page or a password grant on `scorpio`.
- the default users `factory-admin`, `factory-reader`, `kms-deployer-user` and
  `tenant-admin` (decisions 13 and 14), with the passwords of their Secrets.

The service accounts sign in with client secrets; Keycloak's brute-force detection is
per user and counts no failed client authentication. The master realm's `admin`, which
the chart's Jobs use, is in the master realm, whose settings this change leaves as they
are.

No end-to-end test signs in with wrong passwords against a shared user: the login-theme
test gives its own test user's old password once, after changing it; every other
password grant uses the password from a Secret. The new tests lock only their own
dedicated user and clear its lockout and delete it afterwards.

An administrator ends a lockout in the admin console (*Users* → the user → the
*temporarily locked* switch off) or through the admin API:
`DELETE /admin/realms/iff/attack-detection/brute-force/users/{id}` for one user,
`DELETE /admin/realms/iff/attack-detection/brute-force/users` for all.
`helm/README.md` documents both.

Alternatives: permanent lockout (an attacker disables any user for good);
a lower failure factor (more accidental lockouts of devices' onboarding users);
no protection.

### 13. A default user for each operator role

`factory-admin` (`Factory-Admin` on `scorpio` and `fuseki`, the mapping `realm_user` has
today), `factory-reader` (`Factory-Reader` on both) and `kms-deployer-user` (the realm
role `kms-admin`, which XANA's KMS deploy checks among realm roles, decision 3) let a
platform be used and tested with each role from the start, without the installer's
all-purpose `realm_user`. Each password is generated once (`randAlphaNum 32` in
`helm/common.gotmpl`) and kept in its own Secret `credential-iff-<username>` (keys
`username`, `password`, labelled for backup) with `lookup`, as
`credential-iff-realm-user-iff` is; the realm import reads the Secret when it exists,
so a re-rendered import matches the Secret. `lookup` returns nothing in
`helm template` and dry runs, so a rendering there shows a fresh value; only an
install or upgrade against the cluster keeps it. The passwords are permanent: these
users are for tools, tests and first steps, like `realm_user`, whose password is
permanent too.

Each user has a first name, a last name and an e-mail address
`<username>@example.com` with `emailVerified` true: Keycloak 25's user profile
requires the three attributes for users, and adds the required action `VERIFY_PROFILE`
to a user who lacks one, which would refuse password grants. `realm_user` uses
`user@example.com`; `example.com` is reserved for examples and delivers no mail. The
factory users hold the realm role `offline_access`, as `realm_user` does, so that their
`scorpio` refresh tokens behave like every other user's.

On an existing realm the Job creates a missing user with these attributes and the
password of its Secret, and gives an existing one the roles it lacks (adding a held role
changes nothing). It never sets the password of a user that exists, never removes a
role and never changes other attributes: an administrator may have changed them on
purpose. `keycloak.defaultUsers.enabled` turns the users, their Secrets and their part
of the Job on; turning it off later removes nothing from the realm.

The users are on only in the local environment: the value defaults to `false` in
`helm/values.yaml.gotmpl` and is `true` in `helm/environment/default.yaml`, where the
end-to-end tests and first steps need them. A production platform gets no standing
permanent password with `Factory-Admin` unless it asks for one. Who can read their
Secrets, and those of `tenant-admin` and the XANA clients, in the platform's namespace:

- cluster administrators and every subject bound to Kubernetes' `admin` or `edit` role in
  the namespace;
- the ServiceAccount `kms-deployer` (its Role allows `get` and `list` on every Secret of
  the namespace);
- the ServiceAccount `beamservices-operator`, which is bound to `cluster-admin`;
- Velero: the Secrets carry the label `velero-backup: "true"`, which the Velero
  Schedule of the platform (`helm/charts/velero/templates/schedule.yaml`) selects, so
  every backup holds them as they are in the cluster, and whoever reads the backup
  bucket reads the passwords.

`helm/README.md` lists these readers, so that an installation that turns the users on
knows who holds their passwords.

Alternatives: no default users (every platform starts with `realm_user` only, which
holds every role and is shared by the tests); one Secret with every password (one
`kubectl` read hands out every role); on by default everywhere (a permanent
`Factory-Admin` password on every production platform, readable by the subjects above
and in every backup); no backup label (a restored platform would get new passwords that
do not match the users in its restored database).

### 14. The first superuser is `tenant-admin`, with a one-time password

`tenant-admin` holds only `Tenant-Admin` (decision 2: no data rights), and its generated
password in `credential-iff-tenant-admin` is temporary: the user has the required action
`UPDATE_PASSWORD`, so Keycloak's login page asks for an own password at the first
sign-in. After that the Secret's value no longer works, and nobody who can read the
namespace's Secrets can act as the superuser. A password grant cannot run a required
action; Keycloak refuses it with "Account is not fully set up", so the user signs in the
first time through a client with the browser flow (`xana-operator`, decision 15, or
Keycloak's account console).

`realm_user` no longer gets `Tenant-Admin` on a new realm: it is the installer's
technical user, its password is permanent and readable by everyone with access to the
namespace, and the tests and tools use it. On an existing realm the Job neither gives
nor removes it: a platform whose superuser was `realm_user` keeps working, and an
administrator removes the role by hand when `tenant-admin` is set up.

When the one-time password expired (a temporary password expires only under a password
policy with an expiry, which the realm does not set, or when an administrator's
*execute actions* link times out) or is no longer known, an
administrator sets a new temporary password in the admin console (*Users* →
`tenant-admin` → *Credentials* → *Reset password*, *Temporary* on) or with `kcadm.sh
update users/<id>/reset-password -r iff -f -` in the Keycloak pod, the JSON with
`"temporary": true` from stdin so that the password is no argument, and adds
`UPDATE_PASSWORD` again;
`helm/README.md` gives both. The Job does not reset it: it cannot tell a forgotten
password from one the user set.

`keycloak.tenantAdmin.enabled` (default `true`) turns the user, its Secret and its part
of the Job off, for an installation that names its superuser otherwise.

The one-time password does not expire by itself: until the first sign-in, whoever can
read `credential-iff-tenant-admin` can sign in first and become the superuser. So:

- On every run, while `tenant-admin` exists with `UPDATE_PASSWORD`, the Job logs a
  warning: `WARNING user tenant-admin: one-time password not used yet (user created
  <date>); whoever can read Secret credential-iff-tenant-admin can claim the superuser:
  sign in now, or issue a new one-time password as helm/README.md says`.
- Once `tenant-admin` exists without `UPDATE_PASSWORD` and the Secret still holds a
  password, the Job empties the Secret's `password` and adds the key `status` with
  `used: tenant-admin set an own password; this Secret holds no password`, and logs
  `Secret credential-iff-tenant-admin: one-time password removed, it was used`. The
  value no longer works then, but an old password of the superuser should not stay
  readable.
- The Secret's template keeps every key of an existing Secret as it is (`lookup`), so an
  empty `password` and `status` survive every upgrade; Helm sees no change.
- An empty `password` never creates a user: the realm import leaves `tenant-admin` out
  when the Secret exists with an empty password, and the Job logs
  `user tenant-admin: missing, not added: Secret credential-iff-tenant-admin holds no
  password (its one-time password was used); delete the Secret and upgrade for a new one`.
- A new one-time password (`helm/README.md`): delete the Secret and upgrade, which
  generates a new value and, if `tenant-admin` is missing, creates it with it; if the user
  exists, set the Secret's new value as its temporary password in the Keycloak pod with
  `kcadm.sh update users/<id>/reset-password -r iff -f -` and the JSON from stdin
  (`"temporary": true`), never as an argument.

Only the Job changes the Secret, and only that Secret: the Job's pod runs with
`automountServiceAccountToken: false`; a second container, `tenant-admin-secret`
(the `curl` image of the KMS deployer's Job), is the only one with a Kubernetes token
(a projected service-account token of the ServiceAccount `keycloak-xana-identity`,
10 minutes), whose Role allows `get` and `patch` on the Secret
`credential-iff-tenant-admin` alone (`resourceNames`). The `kcadm.sh` container has the
Keycloak credentials and no Kubernetes token; the `tenant-admin-secret` container has
the token and no Keycloak credential; the first tells the second one word through an
`emptyDir` file (`pending`, `used`, `absent`, `empty`, or `failed` if the script stops).
The second patches the Secret only on `used`. Without `keycloak.tenantAdmin.enabled`
there is neither the container nor the ServiceAccount, Role and RoleBinding.

Alternatives: the Job's own container with a token and the patch (one pod holding both
the master realm's admin password and a Kubernetes token); a warning only, with the
README asking the superuser to empty the Secret (relies on a manual step that is easy to
forget); disabling `tenant-admin` after a number of days without a first sign-in (a
platform set up slowly loses its superuser; the warning makes the window visible
instead); a separate Job after the Keycloak Job (a second wait for Keycloak and a
second master-admin token).

Alternatives: keeping `realm_user` as superuser (a shared, permanent, widely readable
password with every right); a permanent password for `tenant-admin` (anyone who reads
the Secret is the superuser forever).

### 15. XANA signs operators in through `xana-operator` with code and PKCE

XANA signs operators in today with a password grant on `scorpio`. A password grant
cannot run required actions, so a user created in XANA with a temporary password, or
`tenant-admin` (decision 14), cannot sign in at all; and every password passes through
XANA. With the authorization code flow at Keycloak's login page, Keycloak runs
`UPDATE_PASSWORD` and every other required action, counts failed sign-ins for its
brute-force protection (decision 12), and binds the session to its own session limits
(decision 11); XANA never sees a password.

The new client `xana-operator` (value `keycloak.xanaOperator.client`) is confidential:
XANA's backend exchanges the code with the client secret, as a server-side client
should. PKCE with `S256` (`pkce.code.challenge.method`) is required on top, so that an
intercepted code is useless without the verifier. The standard flow is the only flow:
no password grant, no implicit flow, no service account (XANA's own runs use `xana`).
The redirect URIs are exactly the configured callbacks, no wildcards, since a wildcard
lets an attacker's page on a matching URL receive codes. The helmfile environments do
not know XANA's host; XANA's own chart uses `xana.local` locally, so the local
environment (`helm/environment/default.yaml`) sets
`http://xana.local/api/auth/callback` and `http://xana.local/`, and the other
environments leave them empty: the client exists, refuses every sign-in until an
installation sets `keycloak.xanaOperator.redirectUris` and
`keycloak.xanaOperator.postLogoutRedirectUris`, and `helm/README.md` says so.
Front-channel logout is off: XANA ends a session with the end-session endpoint.

The rendering refuses unsafe URIs, so that a mistake in an installation's values fails
the deployment instead of weakening the client (`fail` in the template, with a message
that names the value and the URI): every redirect and post-logout redirect URI must be
absolute, without `*` anywhere and without a fragment; it must use `https` unless
`keycloak.xanaOperator.allowHttpRedirectUris` is `true`, which only the local
environment sets (`helm/environment/default.yaml`, for `http://xana.local`); and a
post-logout redirect URI must not be `+`, Keycloak's shorthand for "the redirect URIs".
`webOrigins` stays empty, in the import and set by the Job on every run: XANA's backend
exchanges the code server-side, and the browser never calls Keycloak's token endpoint
across origins, so no origin needs CORS.

What Keycloak cannot check, XANA must do (contract, *XANA signs operators in safely*):
send a fresh, unguessable `state` with each authorization request, bound to the
browser's session, and refuse a callback whose `state` does not match before any code
exchange; send a fresh `nonce` and refuse an ID token whose `nonce` differs; and send a
fresh PKCE verifier per sign-in (`S256`), which Keycloak enforces.

`scorpio` stays as it is: devices' tools, the tests, `ttl_test.py`, `loadgen.py` and
users with scripts use its password grant.

The client secret is generated once into `keycloak-client-secret-xana-operator`, keys
`CLIENT_ID` and `CLIENT_SECRET`, by the template of `keycloak-client-secret-xana`, and
the realm import reads it from there when it exists (decision 6).

Alternatives for the URI check: an allowlist of hosts in the chart (the chart does not
know XANA's host; the values do); checking in the Job only (a weakened value would
reach the realm import of a new realm). Alternatives: a public client with PKCE only (XANA's backend can keep a secret, and a
confidential client cannot be used by another web page); the code flow on `scorpio`
(a public client with a password grant and `offline_access`, used by many; its
settings cannot be tightened without breaking them).

### 16. What an operator's token carries, and why

The claims are those that XANA and the platform's services read from an operator's
token of `scorpio` today, and no more:

| Claim | From | Read by |
|---|---|---|
| `resource_access.scorpio.roles`: `Factory-Admin`, `Factory-Reader`, `Subscriber` | the user's client roles, scope `roles`, scope mappings | the broker (contract `contracts/context-broker`), the MQTT bridge's ACL, XANA's role checks |
| `resource_access.fuseki.roles`: `Factory-Admin`, `Factory-Reader` | the same | Fuseki |
| `realm_access.roles`: `Tenant-Admin`, `kms-admin` | the user's realm roles, scope `roles`, scope mappings | XANA's user management and KMS deploy |
| `aud` contains `mqtt-broker` | protocol mapper `mqtt-broker-audience`, as on `scorpio` and `xana` | the MQTT bridge (`verify-token-audience`) |
| `aud` contains `scorpio`, `fuseki` | `audience resolve` of scope `roles`, for the clients whose roles the token carries | nothing checks it today; Keycloak adds it |
| `role` | client scope `pgrest_role` | PostgREST, XANA's history view |
| `ifric_company_id`, `ifric_factory_id` | hard-coded claim mappers with `keycloak.ifric.*`, as on `scorpio`, where set | XANA (`auth.py`), IFRIC services |
| `preferred_username`, `name`, `given_name`, `family_name`, `email`, `email_verified` | client scopes `profile`, `email` | XANA's operator display |

The default client scopes are `scorpio`'s (`keycloak.alerta.defaultClientScopes`)
without `offline_access`, so that the profile, e-mail, role and PostgREST claims stay
as they are. `fullScopeAllowed` is false, and scope mappings name the roles above: with
the full scope, the token would also carry every other role of the user, among them the
realm role `offline_access`, `uma_authorization`, the default-roles composite and
`realm-management`'s `manage-users` of a user like `realm_user`, which XANA does not
need (it manages users with `xana-user-admin`). `Factory-Writer` is left out, since
nothing checks it.

No offline token: Keycloak issues an offline refresh token only when the client
session's scopes contain the client scope `offline_access` (decision 11), which must be
a default or optional scope of the client, and the user's realm role `offline_access`
is in the client's role scope. `xana-operator` has neither: the scope is not attached,
and `fullScopeAllowed` false without a scope mapping of `offline_access` keeps the role
out. A request for `scope=offline_access` therefore gives an ordinary refresh token
(`typ` `Refresh`), whose session the realm's session limits end.

### 17. The Job sets `xana-operator`'s security settings on every upgrade

As with the realm's security settings (decision 9), the client's security settings are
set, not only added: on every run the Job sets `publicClient` false, the standard flow
on, the password grant, the implicit flow and the service account off,
`fullScopeAllowed` false, the PKCE method `S256`, the redirect URIs and post-logout
redirect URIs to the configured ones; sets the scope mappings to exactly those of
decision 16 (adds a missing one, removes every other, realm or client role, and logs
each removal); and removes `offline_access` from the client's default and optional
scopes if it is there. It creates the client if missing, with the secret from its
Secret, the default scopes and the protocol mappers of decision 16; on a client that
exists it creates a missing mapper, puts each configured mapper back whole (its type and
its whole config, `kcadm.sh update --no-merge` with the mapper's id), and removes every
mapper that is not configured, logging each. It never
changes the secret of a client that exists: XANA reads the Secret, and rotating it is
documented (decision 6). A weakened client (a hand-made password grant, a wildcard
redirect URI, `offline_access`, a scope mapping or mapper added by hand, a changed `sub`
mapper) is therefore put back on the next upgrade. Redirect URIs
are changed through the values, not the admin console; `helm/README.md` says so.

Alternatives: creating it only (a client weakened by hand stays weak); a separate Job
(one more wait and token).

### 18. The Job says which Secret's password applies, and its log stays

A platform on which a default user existed before the chart created it (for example a
`factory-admin` made by hand) keeps that user's password, as decision 13 wants; but the
user's Secret `credential-iff-<username>` then holds a password that does not work, and
the README's command for reading it misleads. The admin API cannot check a password: only
a sign-in can, which the realm counts as a failed sign-in for its brute-force protection
(decision 12) and records as a `LOGIN_ERROR` event (decision 10), on every upgrade. So the
Job does not check; it logs one line per default user and `tenant-admin`:

- `user <username>: added with the password of Secret credential-iff-<username>` (for
  `tenant-admin` with `(one-time: Keycloak asks for a new one at the first sign-in)`)
  when it created the user;
- `user <username>: exists, password not changed; the password in Secret credential-iff-<username> may not apply to it`
  when the user existed.

The lines that the user holds its roles stay as they are. "May": the Secret's password
does apply when the realm import or an earlier run created the user with it and nobody
changed it since, which the Job cannot tell from a change by hand. `helm/README.md`
says when it applies and how to make it apply: set the Secret's password with
`kcadm.sh update users/<id>/reset-password -f -` (from stdin) in the Keycloak pod or in
the admin console, or delete the user so
that the next upgrade creates it with the Secret's password.

The Job's hook delete policy becomes `before-hook-creation` only (it was
`before-hook-creation,hook-succeeded`): a succeeded Job stays with its pod until the
next upgrade replaces it, so `kubectl -n iff logs job/keycloak-xana-identity` shows the
last run's lines. The script prints no secret (its unit test, and an end-to-end check of
the log, decision 22), so the log may stay.

Alternatives: a test sign-in with the Secret's password (failed sign-ins and events on
every upgrade, and a lockout after ten upgrades within the brute-force window); setting the
password of an existing user (overwrites an administrator's choice, which decision 13
forbids); a `ttlSecondsAfterFinished` (Helm's `hook-succeeded` deletes the Job at once
anyway, and a fixed time is either too short to read or arbitrary).

### 19. A XANA login theme, only for `xana-operator`

The sign-in stays a redirect to Keycloak's login page for everyone (decision 15), but an
operator who signs in to XANA should see a page that looks like XANA, not like the
platform's `fusion`. Keycloak chooses the login theme per client when the client has the
attribute `login_theme`, and falls back to the realm's `loginTheme` otherwise. So the
Keycloak image gets a second login theme, `xana`, and only `xana-operator` gets
`login_theme`, from the value `keycloak.xanaOperator.loginTheme` (default `xana`). The
realm's `loginTheme` stays `fusion`: Keycloak's consoles, Alerta and every other client
keep their pages. An empty value leaves the client on the realm's theme; another theme of
the image can be named instead. The attribute is part of `keycloak.xanaOperatorSettings`,
so the realm import has it and the Job sets it on every run with the client's other
settings (decision 17), field by field with `-s` (Keycloak 25's `kcadm update` sends an
empty body for a merged file from stdin).

The theme's parent is `base`, as `fusion`'s is since the fix of #1373 and #1374, and not
`fusion`:
`fusion` renders the sign-in form with its own `login.ftl` (a page of its own, with
PatternFly 3 from Keycloak's common resources and the IndustryFusion header), and its
`messages_en.properties` are the account console's. With `fusion` as parent, `xana` would
still override the template, the sign-in form, the styles, the PatternFly styles and all
class mappings, and inherit nothing it wants. With `base` it overrides only
`template.ftl` (the page around every form: XANA's card, mark and wordmark), its
messages (the wording) and its class mappings and styles; every page (`login.ftl`,
`login-update-password.ftl`, `login-reset-password.ftl`, `error.ftl`, `info.ftl`,
`login-page-expired.ftl`, `logout-confirm.ftl`, …) comes from `base` and keeps
Keycloak 25's form ids, fields and scripts, which the end-to-end tests and XANA's
sign-in rely on. `base`'s `login.ftl` offers "forgot password" and "register" only when the
realm allows them, and the realm allows neither, so the theme adds no link.

The look is XANA's own (XANA-AI-PDT, `frontend/`, Apache-2.0, IndustryFusion): the
colour tokens of `src/ui/tokens.css` (dark first, light by the browser's
`prefers-color-scheme`), the card and sign-in layout of `src/app/app.css` and
`src/ui/ui.css`, the ring mark and the "XANA AI" wordmark of `src/assets/brand/` and the
favicons of `public/`, copied into the theme. XANA bundles no font: it uses the system
font stack, and so does the theme. A page loads only the theme's and Keycloak's own
resources, nothing from outside. The theme uses no PatternFly: its class mappings name
its own classes, styled by `css/xana.css`.

Alternatives: the realm's `loginTheme` `xana` (every client's sign-in would look like
XANA); XANA's own sign-in form with a password grant (decision 15 rules it out);
`keycloak` as parent (PatternFly 5 pages restyled against their grain, and Keycloak's
look shows through on every page the CSS misses).

### 20. `xana-user-admin` holds `manage-users` and nothing else

The first proposal gave `xana-user-admin` `view-users`, `query-users`, `manage-users`,
`view-clients` and `view-realm`, so that XANA could find the role ids of `scorpio` and
`fuseki` (`GET /clients?clientId=…`, `GET /clients/{id}/roles/{name}`) and of the realm
roles (`GET /roles/{name}`). In Keycloak 25 without fine-grained admin permissions,
`view-clients` also reads every client's secret. Measured on the platform's Keycloak
25.0.0 (realm `iff`): a token of `xana-user-admin` with those roles reads the secret of
the confidential client `xana` (`GET /clients/{id}/client-secret`, `200`), and
`GET /clients?clientId=xana` returns it unmasked. A leaked user-management secret would
hand out every client secret, data clients included.

Measured on a throwaway Keycloak 25.0.0 with a realm like the platform's (confidential
`scorpio`- and `fuseki`-like clients with `Factory-Admin` and `Factory-Reader`, a
confidential client with a secret, realm roles `Tenant-Admin` and `kms-admin`, a realm
user with `Tenant-Admin`), the service account of a test client holding the role sets
below (HTTP status per call):

| Call (admin API of the realm) | first proposal¹ | `query-clients`, `query-users`, `view-users`, `manage-users` | `query-users`, `view-users`, `manage-users` | `manage-users` |
|---|---|---|---|---|
| `GET /clients?clientId=scorpio` | 200, with its secret | 200, empty list | 200, empty list | 403 |
| `GET /clients/{scorpio}/roles/Factory-Reader` | 200 | 403 | 403 | 403 |
| `GET /clients/{scorpio}/roles` | 200 | 200 | 403 | 403 |
| `GET /roles/kms-admin` | 200 | 403 | 403 | 403 |
| `GET /users/{id}/role-mappings/realm/available` | 200 | 200 | 200 | 200 |
| `GET /users/{id}/role-mappings/clients/{scorpio}/available` | 200 | 200 | 200 | 200 |
| `GET /ui-ext/available-roles/users/{id}?search=Factory` | not run | 200 | 200 | 200 |
| `GET /users`, `/users/count`, `/users/{id}` | 200 | 200 | 200 | 200 |
| `POST /users`, `PUT /users/{id}` (enable, disable), `PUT …/reset-password`, `POST …/logout`, `DELETE /users/{id}` | 201, 204 | 201, 204 | 201, 204 | 201, 204 |
| `GET /users/{id}/role-mappings`, `…/realm/composite` | 200 | 200 | 200 | 200 |
| `POST`/`DELETE` role mappings of `Factory-Admin`, `Factory-Reader` (both clients), `kms-admin` | 204 | 204 | 204 | 204 |
| `GET /clients/{xana}/client-secret`, `GET /clients/{xana}` | 200, the secret | 403 | 403 | 403 |
| `POST /clients/{xana}/client-secret` (regenerate) | 403 | 403 | 403 | 403 |
| `GET` (the realm's representation) | 200 | 200 | 200 | 200 |

¹ `view-users`, `query-users`, `manage-users`, `view-clients`, `view-realm`, plus
`query-clients` and `query-groups`, which the platform's service account holds as well.

`query-clients` lets the clients list answer, but Keycloak 25 puts a client in it only
when the caller may view that client (`ClientsResource.getClients` checks
`canView(client)` for the full and for the brief representation alike), so without
`view-clients` no documented admin endpoint turns a client ID into the client's id.
`view-users` and `query-users` add nothing to `manage-users` for XANA's calls. The
realm's representation answers `200` to every set; it holds no secret, so `view-realm`
is not needed for it either.

`xana-user-admin`'s service account therefore holds exactly `manage-users`. XANA's
calls change (XANA-AI-PDT, change `tenant-user-management`, done there):

- A realm role (`kms-admin`) is found in
  `GET /users/{id}/role-mappings/realm/available` of the user it is for, by name,
  instead of `GET /roles/{name}`.
- A client role (`Factory-Admin`, `Factory-Reader` on `scorpio` and `fuseki`) is found
  in `GET /ui-ext/available-roles/users/{id}?first=0&max=100&search=<role name>` of the
  user it is for: each entry has the role's `id` and name (`role`), the client's client
  ID (`client`) and the client's id (`clientId`); XANA takes the entry whose `client`
  and `role` match and maps it with
  `POST /users/{id}/role-mappings/clients/{entry.clientId}`. This replaces
  `GET /clients?clientId=…` and `GET /clients/{id}/roles/{name}`.
- Both lookups need the user's id, so a new user is created first and its roles are
  looked up then; a role that is missing in the realm undoes the creation, as a failed
  role mapping does today.
- A role the lookup does not list is either missing in the realm or held by the user
  already; XANA tells the two apart with the user's role mappings
  (`GET /users/{id}/role-mappings`, `…/realm/composite`), which it reads anyway.
- Removing a role stays as it is: the ids come from the user's own role mappings.

`ui-ext` is the endpoint Keycloak's admin console uses for its role-mapping dialog; it is
not in Keycloak's documented admin REST API and may change with a Keycloak release. The
platform's end-to-end test of `xana-user-admin` makes exactly these lookups, so a
Keycloak update that changes them fails that test before XANA does.

Alternatives:

- Keeping `view-clients`: every client secret readable with the user-management secret.
  Rejected.
- Fine-grained admin permissions (Keycloak 25: feature `admin-fine-grained-authz`,
  version 1, preview, off by default; a server feature flag plus per-realm
  authorization settings): a `view` permission on `scorpio` and `fuseki` alone would let
  XANA find them, but viewing a client is what reads its secret (`client-secret` checks
  `requireView(client)`), so it would still expose those two secrets. Version 1 also
  cannot keep `manage-users` away from particular users: `UserPermissions.canManage(user)`
  is the realm-wide `manage-users` or a group-scoped `manage-members`, so a restriction
  to non-service-account users or to users without `Tenant-Admin` means taking
  `manage-users` away and managing every user through a group. Not for this change: a
  preview feature, a second permission model for the platform, and Keycloak's later
  releases replace it with a new version. A follow-up after a Keycloak update (see
  *Open questions and follow-ups*).
- Groups per role set (XANA adds a user to `xana-factory-admin` …): no client lookup,
  but XANA's role model and every role given by hand would change; a bigger change than
  the lookup.
- Fixed client ids in the realm import: realms that exist keep their random ids.
- The Job writing the client ids into the Secret or a ConfigMap for XANA: the ids change
  when a client is recreated, and the Job runs only on an upgrade.

### 21. What `manage-users` still allows, and who stops which part

`manage-users` is Keycloak's right to manage every user of the realm. It does not end
at the users XANA shows. Measured on the throwaway Keycloak 25.0.0 of decision 20, with a
service account holding only `manage-users` (the results with the first proposal's set
were the same, except where noted):

| Call by the user-management service account | Answer |
|---|---|
| Give its own service-account user `scorpio`'s `Factory-Admin` | `204`; its next client-credentials token carries `Factory-Admin` |
| Give `xana`'s service-account user `Factory-Admin` | `204` |
| Disable `xana`'s service-account user | `204`; `xana`'s client credentials are then refused (`401`, "User 'service-account-xana' disabled") |
| Delete `xana`'s service-account user | `204`; Keycloak creates a new one on the next use, without its role mappings |
| Create a group; put `xana`'s service-account user in it | `201`; `204` (measured on the throwaway Keycloak 25.0.0 of the security review of the implementation): the group's roles, which an administrator or any holder of a role-mapping right gives it, become the service account's |
| Set a password on a service-account user (`reset-password`, or `credentials` in `PUT /users/{id}`) | `400` "You can not manage credentials for this user"; no credential stored |
| Reset the password of a user who holds `Tenant-Admin` | `204`; the new password signs in |
| Give a user the realm role `Tenant-Admin` | `204` |
| Give a user `realm-management`'s `manage-users`, `view-users`, `query-users`, `query-groups`, `query-clients` or `query-realms` | `204` (roles it holds or that `manage-users` implies) |
| Give a user `realm-admin`, `manage-realm`, `manage-clients`, `view-clients`, `view-realm` or `impersonation` | `403` |
| Impersonate a user | `403` |
| Create a client or a realm role; read the realm's events | `403` |
| Read or regenerate a client secret | `403` (with the first proposal's set the read answered `200`) |

Keycloak checks only the caller's own right for a user (`UserPermissions.canManage(user)`
is the realm-wide `manage-users`), not the target's roles, so a password reset also works
on a user who holds `realm-management` roles, such as `realm_user` (read from the code;
measured on a `Tenant-Admin` holder).

A leaked `xana-user-admin` secret therefore gives:

- data rights: the attacker gives its own service account, or a user it creates, any
  data role (`Factory-Admin` on `scorpio` and `fuseki`, `Subscriber`, `kms-admin`);
- account takeover: it resets the password of any user, every operator, the
  `Tenant-Admin` holders and `realm_user` included, and signs in as them (a temporary
  password with `UPDATE_PASSWORD` or a permanent one, as it chooses);
- lasting access: it creates users and groups, puts users (service accounts included) in
  groups, gives them `Tenant-Admin` or `manage-users`, and
  disables or deletes users, among them the service-account users of `xana` (XANA's
  automatic runs stop) and of the other clients;
- not: a realm administrator, a client or role change, a client secret, impersonation,
  the realm's events.

Who stops which part:

| Guarantee | From |
|---|---|
| No `realm-management` role it does not hold or imply (`realm-admin`, `manage-realm`, `manage-clients`, `view-clients`, `view-realm`, `impersonation`, `view-events`); no impersonation; no change of clients, roles or realm settings; no client secret; no events; no password on a service-account user | Keycloak, on every call |
| The service accounts of `xana` and `xana-user-admin` hold exactly their roles: an extra role given to them (a data role on the user-management account, `Factory-Admin` on `xana`, any `realm-management` role on `xana`) is removed, and the Job's log names it; they are in no group, a membership is removed and named in the log; afterwards their effective roles, composites included, must be exactly what their roles and the default role imply, or the run fails | the Job, on every upgrade only: between a grant or membership and the next upgrade the extra role works |
| A user created or changed through XANA gets only the roles of XANA's three sets; XANA never acts on a service-account user, on a user holding a `realm-management` role (`realm_user` among them), on a `Tenant-Admin` holder or on the signed-in operator | XANA, for requests through XANA only; a holder of the secret bypasses it |
| Who gave which role to whom | Keycloak's admin events with their representation (decision 10) for every caller; XANA's audit record for requests through XANA |

The Job's enforcement (decision 5) covers the service accounts it owns. It does not take
roles away from human users: it cannot tell a grant by an attacker from one by an
administrator. What is left after a leak — users created or taken over, `Tenant-Admin`
given — is found in the admin events and undone by an administrator, who also rotates
the secret (`helm/README.md`). Only XANA's namespace holds a copy of the secret, and
XANA keeps it in its backend (XANA-AI-PDT, `tenant-user-management`).

Alternatives: fine-grained admin permissions to keep `manage-users` away from service
accounts and superusers (decision 20: preview, and version 1 cannot scope users but by
group); the superuser's own token against the admin API instead of a standing secret
(decision 4: every superuser could then bypass XANA's rules in Keycloak's console);
enforcing the service accounts' roles continuously (a controller or a CronJob with the
master realm's admin: a standing admin credential in a long-running pod, for a check an
upgrade already makes).

### 22. The Job keeps its credentials out of its log, its arguments and the Kubernetes API

The Job holds the master realm's admin password, the three client secrets and the
passwords of the default users and `tenant-admin`. The first version passed the admin
password as `kcadm.sh config credentials --password "$ADMIN_PASSWORD"`, and the client
secrets and user passwords as `-s secret=…` and `-s credentials=…`: arguments of the
`kcadm.sh` process, visible in its command line (`/proc/<pid>/cmdline`) to whoever can
list processes in the container or on the node while it runs. Now:

- The login reads the password from the environment variable `KC_CLI_PASSWORD`, set for
  that one command only: `KC_CLI_PASSWORD="$ADMIN_PASSWORD" kcadm.sh config credentials
  --server … --realm master --user "$ADMIN_USER"`. Measured with Keycloak 25.0.0's
  `kcadm.sh`: the login succeeds without `--password`; a later command run with
  `KC_CLI_PASSWORD` still set starts a new login instead of using the stored session
  and fails, so the variable must not be exported.
- A client with its secret and a user with its password are created with
  `kcadm.sh create clients -f -` and `kcadm.sh create users -f -`, the JSON written to
  stdin by a here-document from the environment; measured: `create clients -f -` stores
  the secret from stdin, and `update users/<id>/reset-password -f -` sets a password from
  stdin. `kcadm.sh set-password` is not used: it takes the new password as an argument
  or from `KC_CLI_PASSWORD`, which would clash with the stored session as above.
- The Secrets reach the container as environment variables from `secretKeyRef`, as
  before; the script has no `set -x`, prints no variable that holds one, and sends the
  output of `kcadm.sh create` (an id) to `/dev/null` or to its log line only as an id.
- `kcadm.sh`'s session file, which holds the master admin's access and refresh tokens,
  lives in a memory `emptyDir` mounted only into the `kcadm.sh` container, not in the
  image's file system.
- The pod has `automountServiceAccountToken: false`; the only Kubernetes token is the
  one of decision 14's `tenant-admin-secret` container.
- The Job's pod runs as non-root (`runAsNonRoot`, the images' own users: `1000` for the
  Keycloak image, `100` for the `curl` image) with the seccomp profile `RuntimeDefault`;
  each container without privilege escalation, with every capability dropped and a
  read-only root file system. What they write is in memory `emptyDir`s: `kcadm.sh`'s
  session in `/kcadm`, the JVM's temporary files in a `/tmp` of the `kcadm` container, the
  handoff word in `/handoff`, and the token header file in a `/tmp` of the
  `tenant-admin-secret` container only. Measured with Docker (`--read-only`, `--user`,
  `--cap-drop ALL`, `no-new-privileges`): the script runs against a throwaway Keycloak
  25.0.0 with the realm import; `kcadm.sh` with `--config` writes nothing else; the `curl`
  container needs its `/tmp`.
- The script holds the master realm's admin credentials, so no value of the chart's
  values reaches it unchecked: rendering fails for an operator-client URI outside the
  strict form `https://host[:port]/path` (a host of letters, digits, `.` and `-`; a path
  of RFC 3986's unreserved characters, `/` and percent-encodings; no query), a login
  theme that is not of lower-case letters, digits and `-`, and a name, port, path, boolean
  or event type the script uses that is not of its form. `squote` and `quote` alone would
  not do: neither escapes a quote inside the value for the shell.
- `json_string`, which puts client ids, secrets and passwords from the Secrets into the
  JSON on stdin, escapes `\`, `"` and every control character (`\u00XX`, with `sed -z`
  so that newlines are included): the Keycloak image has no `jq`, and a Secret may hold
  anything.
- The wait for Keycloak's login ends after 60 tries of 10 seconds, failing the run with
  a message, instead of waiting until Helm's hook timeout.
- The `curl` image is the KMS deployer Job's, by tag: the offline and air-gapped
  installations copy images with `docker pull`, `tag` and `push`, which changes the
  digest, so a digest in the chart would not resolve there (*Open questions and
  follow-ups*).
- An end-to-end check reads the Job's log after a run and finds none of the values of the
  Secrets the Job reads (`keycloak-initial-admin`, the three
  `keycloak-client-secret-xana*`, the `credential-iff-*` of the default users and
  `tenant-admin`).

The master realm's initial admin is what the Job and the existing `kms-deployer` and
`scorpio` mapper Jobs log in with; it can change every realm. An admin of the master
realm that holds only the roles of the client `iff-realm` (Keycloak's per-realm admin
client in the master realm) would limit a leak of the Job's credential to the realm
`iff`. It needs a new standing credential, its creation on new and existing platforms
and the change of three Jobs, so it is a follow-up (*Open questions and follow-ups*).

Alternatives: the password in a file (`kcadm.sh` 25 has no option to read a password
from a file; stdin is what it offers); `curl` against the admin API with the token from
a file (JSON parsing in shell, decision 5).

### 23. No authorization claim from a user attribute

`manage-users` writes every user's attributes. A claim that a component uses to decide
what a token may do must therefore not come from a user attribute, or a holder of
`xana-user-admin`'s secret could widen a user's rights through it. The claims the
platform and XANA read are:

- the roles (`realm_access`, `resource_access`), from role mappings, which `manage-users`
  can change anyway and which the guarantees of decision 21 cover;
- `ifric_company_id` and `ifric_factory_id`, from hard-coded claim mappers with the Helm
  values `keycloak.ifric.*` on `scorpio` and `xana-operator` (`oidc-hardcoded-claim-mapper`
  in `keycloak-realm.yaml`), not from a user attribute;
- `aud`, from the audience mappers; `role`, from the client scope `pgrest_role`, a
  hard-coded value; the user's name and e-mail, which name the user and grant nothing.

The realm has user-attribute mappers outside this change: the client scope `if-company`
and the client `fusion-frontend` map the user attribute `IF_COMPANY` to the claim
`IF_COMPANY`, and the standard `profile` scope maps attributes such as `locale`. No
component in this repository reads `IF_COMPANY`, and neither `xana-operator` nor `xana`
has those scopes. Keycloak 25's user profile, moreover, stores no attribute it does not
declare unless the realm enables unmanaged attributes: measured, a `PUT /users/{id}` of
the user-management account with `IF_COMPANY` answers `204` and stores nothing on a realm
with the default policy, and stores it once the policy is `ENABLED`. The contract states
that no component may base an authorization decision on a claim from a user attribute,
and the end-to-end test checks that `xana-user-admin` cannot set `IF_COMPANY` on the
platform's realm.

Alternatives: declaring such attributes admin-read-only in the user profile (the
realm declares none that an authorization uses, so there is nothing to protect yet).

## Architectural implications

- `contracts/platform-identity` becomes the place that names the realm's roles and the
  clients other components rely on. XANA-AI-PDT reads the role and Secret names from it.
- The platform relies on the broker's role `Subscriber` (`contracts/context-broker`); a
  broker update may no longer change what it allows.
- The Job `keycloak-xana-identity` now also sets realm settings and `xana-operator`'s
  security settings, so its rule is "adds identity objects, sets the security
  settings" (decisions 9 and 17).
- XANA-AI-PDT's change `operator-sessions` relies on `xana-operator` and its token
  contents (decisions 15 and 16) and drops the password grant on `scorpio`.
- The realm gains a standing secret that can manage users. It is as powerful as
  `realm_user`'s `manage-users`: data rights and the takeover of any user's account for
  whoever holds it (decision 21). Keycloak keeps it from admin roles, impersonation and
  client secrets; the Job resets the service accounts' roles on every upgrade; XANA's
  refusals hold only for requests through XANA.
- The Job `keycloak-xana-identity` also sets the role mappings of the service accounts
  of `xana` and `xana-user-admin` exactly (decision 5); its rule becomes "adds identity
  objects, sets the security settings and the service accounts' roles".
- `gh-1328-kms-deployer`'s design names a realm role `Factory-Admin` that the chart
  does not create; this change does not alter that, and states it here.

## Risks / Trade-offs

- [No platform token carries `sub` on a realm imported before Keycloak 25] → the realm lacks
  Keycloak 25's client scope `basic`; this change gives only `xana-operator` its own mapper
  `sub` (requirement "Operator tokens name the user by id"); the realm-wide fix is #1409.
- [The `production` and `oep` environments don't render on `main`] → a gap older than this
  change (#1398: no `fuseki` section in `production.yaml`, no `namespace` in `oep.yaml`); this
  change's values have defaults or are set in `default.yaml` only, and its chart tests render the
  default environment. An installation from `production.yaml` needs #1398 first, then sets the
  redirect URIs of `xana-operator`.
- [Users are signed out after 8 hours idle or 24 hours] → operators sign in again at
  Keycloak's login page; devices and service accounts are not affected (decision 11).
  The proposal and the upgrade notes in `helm/README.md` name it.
- [Anyone can lock a known user for up to 15 minutes] → temporary only, documented with
  how to unlock (decision 12).
- [An administrator's hand-made realm setting is overwritten on upgrade] → only the
  settings of decisions 10 to 12, documented; the values are the place to change them.

- [The Job runs with the master realm's initial admin] → as the existing KMS deployer
  Job; the Job reads it from `keycloak-initial-admin`, passes it to `kcadm.sh` in the
  environment of the login only, and prints no secret (decision 22). An admin limited to
  the realm `iff` is a follow-up.
- [The Job reads the effective roles of each service account for every client] → about
  25 more `kcadm.sh` calls per service account (each a JVM start, about a second);
  measured on a throwaway Keycloak 25.0.0 with the realm import, a run takes about 140
  seconds. The stable admin API has no call for a user's effective roles of all clients;
  the admin console's `ui-ext/effective-roles/users/{id}` has, but it is undocumented.
- [The effective-role check fails an upgrade] → the log names the service account and
  each role; an administrator finds where it comes from (a group or grant made during the
  run, a role's composites) and runs the upgrade again.
- [A hand-made client named `xana` with other settings] → left as it is (spec); the
  Job logs that it exists, and XANA's health shows what fails.
- [A default user's or `tenant-admin`'s Secret is read by someone with access to the
  namespace] → they act as that user; for `tenant-admin` only until its first sign-in
  (decision 14). The values turn the users off; the README lists every such Secret.
- [`tenant-admin` exists with a forgotten one-time password] → an administrator resets
  it as documented; the Job does not.
- [`xana-operator` has no redirect URIs outside the local environment] → no operator can
  sign in through it until the values are set; XANA keeps using its present sign-in
  until its change `operator-sessions` is deployed.
- [The Job adds the mapper to a hand-made `xana`] → the one addition it makes to an
  existing client; it only widens the token's audience to the MQTT broker, which then
  grants what the client's roles allow.
- [An administrator's hand-made `factory-admin` keeps its password while its Secret
  holds another] → the Job's log says so per user (decision 18), and `helm/README.md`
  says how to make the Secret's password apply or to have the user recreated.
- [The theme `xana` drifts from XANA's look] → it copies XANA's tokens and brand images
  of today; a new XANA look needs a theme update in this repository. The page's form ids
  and fields are `base`'s, so a drift is only visual.
- [The secret of `xana` leaks] → an attacker reads the factory's data, also from the
  MQTT broker's SparkplugB topics, and can create,
  change or delete any subscription, sending the data to an endpoint of their choice or
  stopping XANA's and other components' notifications; no entity can be changed.
- [The secret of `xana-user-admin` leaks] → the attacker gets data rights and takes over
  any user's account (decision 21): it gives its own service account or new users data
  roles and `Tenant-Admin`, and resets any user's password. No realm administrator, no
  client secret, no impersonation. The next upgrade removes extra roles of the two
  service accounts; users it created or took over are found in the admin events and
  undone by an administrator. Only XANA's namespace gets a copy. Rotating it means setting
  a new secret on the client in Keycloak, writing it to the Secret and redeploying XANA,
  as documented in `helm/README.md`.
- [XANA's user management still uses the first proposal's lookups when the upgrade takes
  `view-clients` away] → its role lookups find no client and it refuses every role
  change until XANA's `tenant-user-management` uses the lookups of decision 20. XANA's
  user management is not released yet, so it ships with the new lookups.

## Open questions and follow-ups

Out of scope for this change, each with an issue of its own:

- #1416: the refresh tokens of password grants on `scorpio` and `device` are offline
  tokens (decision 11) without a maximum lifespan (`offlineSessionMaxLifespanEnabled`
  false); the session limits of this change do not reach them.
- #1417: a `Subscriber` (and a `Factory-Admin`) can point a subscription's notifications
  at any endpoint, cluster-internal ones included (decision 7); the broker's subscription
  targets need a rule of their own.

Follow-ups without an issue yet:

- The `curl` image of the Jobs pinned by digest, once the offline and air-gapped
  installations copy images by digest (decision 22).
- `xana-operator`'s default and optional client scopes set exactly, like its scope
  mappings and mappers; today the Job only removes `offline_access`, so a client scope
  added by hand (for example one with a user-attribute mapper, decision 23) stays.

- An admin of the master realm limited to the realm `iff` (the roles of the master
  realm's client `iff-realm`) for this Job and the `kms-deployer` and `scorpio` mapper
  Jobs, instead of the master realm's initial admin (decision 22).
- Fine-grained admin permissions after a Keycloak update, to keep `manage-users` away
  from service accounts, administrators and `Tenant-Admin` holders in Keycloak itself
  rather than in XANA (decisions 20 and 21).
- A documented replacement for the admin console's `ui-ext` role lookup, if a Keycloak
  update removes it (decision 20); the end-to-end test of `xana-user-admin` notices it.

