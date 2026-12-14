# Proposal: Platform roles and XANA's Keycloak clients for user management

Issue: #1414

## Why

Users of a platform are created by hand in Keycloak today, and XANA-AI-PDT is to let a
tenant superuser create users and give them roles in its GUI. For that the platform's
realm must carry every role XANA assigns or checks, and XANA needs two Keycloak clients
the platform does not have: one to read live data for its automatic diagnostic runs, and
one to manage the realm's users. Once XANA creates users, the realm also has to notice
and slow down password guessing and record who signed in and who changed what: today it
records no events, has no brute-force protection, and keeps a sign-in session for 10
years. The role `kms-admin`, which XANA's KMS deploy already
checks, is not created by the chart at all, so on every platform it has been added by
hand or is missing.

## What Changes

- The local setup (`test/setup-local-ingress.sh`) resolves `xana.local`, the redirect URI of XANA's
  operator client on a local platform, and `fuseki.local` in the cluster's DNS and in `/etc/hosts`, and
  replaces its hosts line on a second run instead of adding another.
- The Keycloak chart creates the roles a platform's operators get, by default, on a new
  realm (realm import) and on an existing one (post-upgrade Job):
  - `Factory-Admin` and `Factory-Reader`, client roles on `scorpio` and on `fuseki`
    (they exist in the import today; the Job adds them where they are missing);
  - `kms-admin`, a realm role (new): may deploy and undeploy KMS packages in XANA;
  - `Tenant-Admin`, a realm role (new): the tenant's superuser, who manages the realm's
    users in XANA. No token carries a data right because of it, but through XANA its
    holder creates users with `Factory-Admin`, `Factory-Reader` or `kms-admin`, so it is
    as strong as those roles;
  - `Subscriber`, a client role on `scorpio` (new): may create, update and delete the
    broker's subscriptions, which the broker allows only to `Factory-Admin` and
    `Subscriber`. It grants no entity writes.
- A user `tenant-admin` holds only `Tenant-Admin`, so every platform starts with one
  superuser. Its password is generated once, kept in the Secret
  `credential-iff-tenant-admin` and is a one-time password: Keycloak asks for a new one
  at the first sign-in (required action `UPDATE_PASSWORD`). Every upgrade warns while
  it is unused; once it was used, the upgrade empties the Secret's password (a second
  container of the Job, whose Kubernetes token may patch only that Secret). The value
  `keycloak.tenantAdmin.enabled` (default `true`) turns it off. The installer's user
  `realm_user` no longer gets `Tenant-Admin` on a new realm; on an existing realm it
  keeps it if it has it.
- Default users, one for each role an operator is given (value
  `keycloak.defaultUsers.enabled`, default `false`, `true` only in the local environment
  `helm/environment/default.yaml`): `factory-admin` (`Factory-Admin` on
  `scorpio` and `fuseki`), `factory-reader` (`Factory-Reader` on both) and
  `kms-deployer-user` (realm role `kms-admin`), each with a generated permanent password
  in its own Secret `credential-iff-<username>` (keys `username`, `password`).
- New confidential client `xana-operator` (name from `keycloak.xanaOperator.client`)
  through which XANA signs operators in with the authorization code flow and PKCE
  (`S256`) at Keycloak's login page, instead of a password grant on `scorpio`: no
  password grant, no implicit flow, no service account; only the configured redirect
  URIs (`keycloak.xanaOperator.redirectUris`, `postLogoutRedirectUris`; set for
  `xana.local` in the local environment, empty elsewhere); the rendering fails on a
  wildcard, a fragment, a relative URI, a post-logout `+`, or plain `http` outside the
  local environment; no web origins. XANA must send and check `state` and `nonce` and
  use PKCE. Its tokens carry the claims
  XANA and the platform's services read from an operator's token today (the `scorpio`
  and `fuseki` factory roles, `Subscriber`, `Tenant-Admin`, `kms-admin`, the audience
  `mqtt-broker`, the PostgREST role claim, the IFRIC claims, name and e-mail), and never
  an offline token. Its Secret is `keycloak-client-secret-xana-operator`
  (`CLIENT_ID`, `CLIENT_SECRET`).
- XANA's operators see a Keycloak login page that looks like XANA: a new login theme
  `xana` in the platform's Keycloak image (parent `base`; XANA's colours, mark and
  wordmark; title "Sign in to XANA"; the new-password page says "Set your own password
  to continue to XANA"), set only on `xana-operator` through its client attribute
  `login_theme` (value `keycloak.xanaOperator.loginTheme`, default `xana`; empty for the
  realm's theme). The realm's `loginTheme` stays `fusion` for every other client. The
  upgrade sets the attribute with the client's other security settings.
- New confidential client `xana` with a service account that holds `scorpio`'s
  `Factory-Reader` and `Subscriber` directly (not through the `factory-admin` client
  scope): it reads live data and subscribes to it for XANA's live updates and machine
  events, and changes no entity. Its tokens carry the audience `mqtt-broker`, as the
  `scorpio` client's do, so that the platform's MQTT broker accepts them for XANA's live
  updates. Its Secret is
  `keycloak-client-secret-xana` (`CLIENT_ID`, `CLIENT_SECRET`), the name XANA's chart
  already looks for.
- New confidential client `xana-user-admin` with a service account that holds exactly one
  role, `realm-management`'s `manage-users`: no `view-clients`, which in Keycloak 25 reads
  every client's secret, no `view-realm`, no `query-clients`, never `realm-admin`. XANA
  finds the roles it assigns through the user's available role mappings instead of the
  clients' and roles' endpoints. Its Secret is `keycloak-client-secret-xana-user-admin`
  (`CLIENT_ID`, `CLIENT_SECRET`).
- On a platform whose realm exists, a post-upgrade Job adds what is missing (roles,
  the default users and `tenant-admin` with their roles, the three clients, their
  service-account roles and `xana`'s audience mapper for `mqtt-broker`) through
  the admin API, and changes or removes nothing that exists, except the realm's
  security settings and the security settings of `xana-operator` (flows, PKCE,
  redirect URIs, role scope, no `offline_access`, login theme), which it sets to the
  configured values, and the role mappings of the service accounts of `xana` and
  `xana-user-admin`, which it sets to exactly their roles, removing and logging every
  other role. It never changes an existing user's password and only adds missing
  roles. Its log names, per default user, whether it added the user with the password of
  its Secret, or found it existing, so that the Secret's password may not apply; the Job
  stays after a successful run, so that `kubectl logs` shows it until the next upgrade.
- The realm's security settings, each a Helm value under `keycloak.realmSecurity`, on
  a new realm (realm import) and on an existing one (the same post-upgrade Job, which
  sets them to the configured values):
  - events: sign-ins, sign-outs, failed sign-ins, failed token exchanges and refreshes,
    failed client authentications and changes of password, e-mail, profile and second
    factor are recorded and kept 30 days; administration events are recorded with
    their details, so that a role mapping's event names the role, and kept 30 days
    (Keycloak strips passwords and client secrets from them; a regenerated client
    secret is the one exception, so the README rotates secrets by setting one);
  - sessions: an interactive sign-in session ends after 8 hours without use and after
    24 hours at most (it was 10 years); remember-me stays off; offline sessions keep 30
    days without use;
  - brute-force protection: after 10 failed sign-ins a user is locked for 60 seconds,
    longer with further failures, up to 15 minutes; never permanently
    (`maxTemporaryLockouts` pinned to 0 for an installation that turns permanent
    lockout on).
- `helm/README.md` documents the roles, what each allows, how the first superuser
  exists, and how to give the roles: in XANA's user management, or by hand in Keycloak;
  each default user with its roles and how to read its password, and what to do when the
  user existed before and its Secret's password does not apply; the first sign-in of
  `tenant-admin`, how to turn it off, and how to reset its one-time password;
  `xana-operator`'s login theme and how to switch it off.

## Capabilities

### New Capabilities

- `contracts/platform-identity`: the roles of the platform's realm that other
  components check, who holds them from the start (the default users and the tenant
  admin), and the Keycloak clients the platform provides to XANA (`xana`,
  `xana-user-admin`, `xana-operator`), with their rights, their token contents and
  Secrets, on new and on existing realms.

- `helm/keycloak-realm-security`: the security settings of the realm `iff` (events,
  session limits, brute-force protection), their defaults as Helm values, on new and
  on existing realms.

### Modified Capabilities

- `contracts/context-broker`: the platform now relies on the broker's role
  `Subscriber`, which a token needs, next to `Factory-Reader`, to manage subscriptions
  without entity writes. The role leaves the list of what the platform does not rely on,
  and a requirement states what it allows and what it refuses.

## Out of Scope

- The master realm's settings, a password policy, second factors, and sending
  Keycloak's events to a system outside Keycloak.
- XANA's side: per-operator sessions, the user management API and page, and the audit
  record. They are the XANA-AI-PDT changes `operator-sessions` and
  `tenant-user-management`.
- Several tenants in one realm (groups, organisations): one realm is one tenant.
- The offline refresh tokens of password grants on `scorpio` and `device`, which have no
  maximum lifespan (#1416), and the endpoints a subscription may send notifications to
  (#1417).
- E-mail invitations: the platform has no SMTP; XANA gives temporary passwords.
- XANA's switch from the password grant on `scorpio` to `xana-operator` (XANA-AI-PDT
  change `operator-sessions`); `scorpio` keeps its password grant for devices' tools,
  the tests and other users.
- Changing a default user that exists: the upgrade never resets a password, removes a
  role or recreates a user that an administrator changed.
- `Factory-Writer`: kept as it is, not assigned by XANA, since neither the broker nor
  XANA checks it.
- The `factory-admin` client scope and its role mapper (`scorpio.Factory-Admin`), which
  `ngsild-updates` and `kms-deployer` use, are left as they are. The new `xana` client
  does not use that scope, since it must not get `Factory-Admin`.
- Fine-grained admin permissions in Keycloak (a preview feature in Keycloak 25, whose
  version 1 cannot keep `manage-users` away from particular users): XANA enforces which
  roles may be given and to whom, the upgrade enforces the service accounts' roles.

## Impact

- Measured on k3d: a `xana` token with only `Factory-Reader` reads entities and lists
  subscriptions (`200`) but is refused a subscription create (`403`), so XANA's live
  updates and machine events, which run on `xana`, cannot start.
- Measured on k3d: XANA connects to the MQTT broker with a `xana` token (username
  `xana-explorer`), and the MQTT bridge, which checks the audience `mqtt-broker`
  (`verify-token-audience`), refuses it with "Token decoding error": the token's `aud`
  is `["scorpio","account"]`, while an operator's token of the `scorpio` client carries
  `mqtt-broker` through the client's audience mapper.
- Sessions: users who sign in through Keycloak's login page (the account and admin
  consoles, Alerta's sign-in, XANA's operators if XANA uses that login) must sign in
  again after 8 hours without use and after 24 hours. Alerta keeps its own token after
  the sign-in, so a signed-in Alerta user is asked again only at the next sign-in.
  Not affected: devices, whose refresh tokens are offline tokens (the client `device`
  has the default scope `offline_access`; NgsildAgent refreshes and never repeats the
  password), refresh tokens of other clients with `offline_access` among their default
  scopes (`scorpio`, `alerta-ui`), and service accounts (client credentials:
  `ngsild-updates`, `kms-deployer`, `xana`, `xana-user-admin`, `fuseki`), which get no
  refresh token. No platform component uses a password grant with a refresh.
- Brute force: anyone who knows a username can lock that user for up to 15 minutes with
  wrong passwords. Accounts that sign in with a password: the users devices are
  onboarded with (one password grant per onboarding, by a person), `realm_user` (used by
  the end-to-end tests and tools with the password from its Secret) and operators. An
  administrator unlocks a user in the admin console or through the admin API, as
  `helm/README.md` documents.
- Upgrade: the Job sets the events, session and brute-force settings of an existing
  realm to the configured values, also when they were changed by hand.
- Components: `Keycloak/themes` (the login theme `xana`, built into the platform's
  Keycloak image), `helm/charts/keycloak` (realm import, Secrets, a post-upgrade Job),
  `helm/common.gotmpl` and `helm/values.yaml.gotmpl` (three client secrets, four user
  passwords, the client names and `xana-operator`'s redirect URIs),
  `helm/environment/default.yaml` (the local redirect URIs of `xana-operator`), `helm/README.md`, the chart's unit tests (`test/bats-unit`), the Keycloak
  end-to-end tests (`test/bats/test-keycloak`) and the context broker's contract test
  (`test/context-broker`).
- Contract between components: yes. `contracts/platform-identity` is what XANA-AI-PDT
  relies on: the role names, the client names and the Secret names and keys.
  `contracts/context-broker` gains the role `Subscriber`, which the broker fork
  already checks; the context broker's contract test checks it.
- Security: a new standing secret that can manage the realm's users. It sits in a
  Secret of the platform namespace and is copied only into XANA's namespace by XANA's
  chart. `manage-users` reaches every user of the realm: whoever holds the secret can
  give its own service account or new users data roles and `Tenant-Admin`, and reset
  any user's password (measured on Keycloak 25.0.0). Keycloak refuses it admin roles it
  does not hold, impersonation, client and realm changes and client secrets; the
  upgrade removes extra roles of XANA's two service accounts; XANA refuses, for
  requests through XANA, roles outside its three sets and changes to service accounts,
  administrators, superusers and the caller. The design (decision 21) says which
  guarantee comes from where.
- No change for running clients: existing clients, roles and users are left as they are.
  The realm's security settings change as described above.
- New standing passwords: the default users' (local environment only, unless an
  installation turns them on) and `tenant-admin`'s, each in a Secret of the platform
  namespace, labelled for Velero's backups and readable by cluster administrators, the
  namespace's `admin` and `edit` subjects and the ServiceAccounts `kms-deployer` and
  `beamservices-operator`. `tenant-admin`'s is usable only once, to set an own password,
  and is removed from its Secret once used. An installation that does not want them sets
  `keycloak.defaultUsers.enabled` or `keycloak.tenantAdmin.enabled` to `false`; the
  upgrade then creates none, and removes none that exists.
- `xana-operator` without redirect URIs (every environment but the local one) cannot
  sign anyone in until they are set; the client exists so that only its URIs need
  setting.
