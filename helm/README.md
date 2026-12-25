# Build and Deployment of Digital Twin Platform
This repo contains Helm charts for deploying the IFF Platform Services.

The [project manual](https://industryfusion.github.io/DigitalTwin/) describes installing and operating the platform
for each release; this page is its section "Deployment in detail".

The Services consist of

* Zalando Postgres Operator
* Strimzi Kafka Operator
* Keycloak Operator
* Scorpio NGSI-LD Context broker with Keycloak integration
* Alerta with Keycloak integration
* Cert-Manager
* Apache Flink Streaming SQL
* SQL scripts for IFF example scenario 
* TimescaleDB and PostRest for generic access


# Building and Installation of Platform Locally

The following setup procedure is executed in the Kubernetes end to end [`test`](../.github/workflows/k8s-tests.yaml) as part of the Continuous Integration procedure. It is tested and regularly executed on `Ubuntu 22.04` and `Ubuntu 24.04`.

---

> **_NOTE_**: All following instructions have to be executed with an account with SUDO permission (i.e. Ubuntu admin user) 

---

The platform has to be prepared only once with the prepare script:
```
(cd ../test && bash ./prepare-platform.sh)
```

After that, the following steps have to be executed (note the round brackets):

```
(cd ../test/bats && bash ./prepare-test.sh)
(cd ../test && bash build-local-platform.sh)
(cd ../test && bash ./install-platform.sh -l -c all)
```

---

> **_NOTE_**: This all can take some time when executed the first time because all the containers have to be downloaded to the local system. Be aware that DockerHub is restricting downloads of anonymous participants.

---

## Building and Installing Behind a Corporate Proxy

If your build/install host requires a proxy for outbound internet access (e.g. a corporate network), export the standard proxy environment variables **before** running any of the scripts above:

```
export HTTP_PROXY=http://your-proxy-host:port
export HTTPS_PROXY=http://your-proxy-host:port
export NO_PROXY=127.0.0.1,localhost,::1,0.0.0.0,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.svc,.cluster.local
```

For a persistent setup, it's recommended to add these to `/etc/environment` on Ubuntu so they apply to every shell session without needing to be re-exported.

**Why this is not a config file setting:** Proxy configuration is intentionally **not** stored in a shared, git-tracked file such as `common.yaml`. The build (docker images, Maven, npm) and deploy (k3d cluster, Helm/helmfile) steps can run on different hosts or networks - each with a different proxy, or no proxy at all - so a single committed value would be wrong for at least one of them. Instead, each host's own OS-level environment is treated as the single source of truth for that host.

**What picks this up automatically:**
* `test/prepare-platform.sh` reads `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` from the environment and configures: the Docker daemon (`/etc/systemd/system/docker.service.d/http-proxy.conf`), the Docker client (`~/.docker/config.json`, so `docker build`/`docker run` inject the proxy into containers automatically), a generated Maven `~/.m2/settings.xml` (Maven does not honor `HTTP_PROXY` env vars on its own), and the k3d cluster nodes (`k3d cluster create -e HTTP_PROXY=...@server:*;agent:*`, since k3d nodes run their own containerd and don't inherit host env vars).
* `helm/env.sh` normalizes the same variables and is sourced by `build-local-platform.sh`, `install-platform.sh`, `install_operators.sh`, `uninstall_operators.sh` and `prepare-airgap.bash`. Since these scripts invoke `docker`, `helm`/`helmfile` (Go binaries that honor `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` automatically for chart repo/registry fetches), and `docker-compose build` as subprocesses, the proxy is inherited consistently without any extra per-tool configuration.
* If `FlinkOperatorWithCoreServices/Dockerfile`'s Maven build steps run behind a proxy, they derive `~/.m2/settings.xml` at build time directly from the `HTTP_PROXY`/`HTTPS_PROXY` build args that Docker automatically forwards once `~/.docker/config.json` is configured as above.

If no proxy environment variables are set, none of the above proxy configuration is applied and behavior is unchanged.



# Accessing Keycloak and Scorpio

1. Login to keycloak with browser using `http://keycloak.local/auth`

   * The username is `admin`, the password can be found by
  
     ```
     kubectl -n iff get secret/keycloak-initial-admin -o=jsonpath='{.data.password}' | base64 -d | xargs echo
     ```
2. Verify that there are 2 realms `master`, `iff`
3. Verify that there is a user in realm `iff`, named: `realm_user`

   * The password for `realm_user` can be found by
     ```
     kubectl -n iff get secret/credential-iff-realm-user-iff -o jsonpath='{.data.password}'| base64 -d | xargs echo
     ```
4. Get token through http://keycloak.local/auth
5. Use ngsi-ld api via `ngsild.local`

## Default users

Besides `realm_user`, the chart creates the first superuser `tenant-admin` in realm `iff`
and, on a local platform, one user for each operator role: on a new platform through the
realm import, on an upgraded one through the post-upgrade Job `keycloak-xana-identity`,
which creates a missing user and gives an existing one the roles it lacks, but never
changes its password or removes a role (OpenSpec capability `contracts/platform-identity`).
Each password is generated at installation and kept across upgrades in the user's own
Secret. The three operator users (`factory-admin`, `factory-reader`,
`kms-deployer-user`) are on only in the local environment (`environment/default.yaml`
sets `keycloak.defaultUsers.enabled: true`; the chart's default is `false`), so that no
other platform gets standing passwords with data rights unless its environment file
turns them on. `default` is also the environment helmfile takes without `-e`: a
production installation must name its own (*Installation Script*, below):

| User | Purpose | Roles | Password (Secret, keys `username`, `password`) |
|---|---|---|---|
| `realm_user` | the installer's technical user: end-to-end tests, tools, first steps | `Factory-Admin` on `scorpio` and `fuseki`, `realm-management` `manage-users` (and `Tenant-Admin` on platforms installed before `tenant-admin` existed) | `credential-iff-realm-user-iff`, permanent |
| `factory-admin` | an operator who reads and changes the factory's data | `Factory-Admin` on `scorpio` and `fuseki` | `credential-iff-factory-admin`, permanent |
| `factory-reader` | an operator who reads the factory's data | `Factory-Reader` on `scorpio` and `fuseki` | `credential-iff-factory-reader`, permanent |
| `kms-deployer-user` | deploys and undeploys KMS packages in XANA | realm role `kms-admin` | `credential-iff-kms-deployer-user`, permanent |
| `tenant-admin` | the first superuser: manages the realm's users in XANA | realm role `Tenant-Admin` only, no data rights | `credential-iff-tenant-admin`, **one-time** |

Read a password with

```
kubectl -n iff get secret/credential-iff-<user> -o jsonpath='{.data.password}' | base64 -d | xargs echo
```

for example `credential-iff-factory-reader`; for `realm_user` see step 3 above. Each of
these users has a first and last name and the e-mail address `<user>@example.com`
(verified), so Keycloak asks for nothing else at the sign-in.

**When a Secret's password does not apply.** The upgrade never changes the password of a
user that exists. So the password in `credential-iff-<user>` works only if the realm
import or the upgrade Job created the user with it and nobody changed it since. It does
not work for a user that existed before the chart created it (for example a
`factory-admin` made by hand on an older platform), nor after an administrator or the
user changed the password. The Job `keycloak-xana-identity` logs one line per user; it
stays after a successful upgrade until the next one, so read its log with

```
kubectl -n iff logs job/keycloak-xana-identity --all-containers | grep -E '^(WARNING )?user '
```

* `user factory-admin: added with the password of Secret credential-iff-factory-admin`:
  this run created the user with the Secret's password (for `tenant-admin` with
  `(one-time: …)`).
* `user factory-admin: exists, password not changed; the password in Secret credential-iff-factory-admin may not apply to it`:
  the user existed. On the upgrade that first brought the default users, this line
  means the user is older than its Secret and the Secret's password does not apply; on
  later upgrades it appears for every user, since the Job cannot check a password
  without a sign-in.

To make the Secret's password apply to such a user:

* with `kcadm.sh` in the Keycloak pod, here for `factory-admin` (a permanent password;
  for `tenant-admin` see the reset below). Every password goes in on stdin, never as an
  argument, which anyone who lists the pod's processes could read: the first line is the
  admin's password for the login (`KC_CLI_PASSWORD`, set for that command only), the
  rest the JSON that `reset-password -f -` reads:

  ```
  ADMIN_USER=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.username}' | base64 -d)
  ADMIN_PASSWORD=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.password}' | base64 -d)
  USER_PASSWORD=$(kubectl -n iff get secret/credential-iff-factory-admin -o jsonpath='{.data.password}' | base64 -d)
  { printf '%s\n' "${ADMIN_PASSWORD}"
    printf '{"type": "password", "value": "%s", "temporary": false}\n' "${USER_PASSWORD}"
  } | kubectl -n iff exec -i keycloak-0 -- sh -c '
    read -r admin_password
    kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
    KC_CLI_PASSWORD="${admin_password}" /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config \
      --server http://localhost:8080/auth --realm master --user "$1" &&
    id=$(kc get users -r iff -q username="$2" -q exact=true --fields id --format csv --noquotes) &&
    kc update "users/${id}/reset-password" -r iff -f -
    rm -f /tmp/kcadm.config' sh "${ADMIN_USER}" factory-admin
  ```

* or in the admin console (step 1), realm `iff`: *Users* → the user → *Credentials* →
  *Reset password*, paste the Secret's password (read as above), *Temporary* off;
* or delete the user (*Users* → the user → *Delete*): the next upgrade creates it with
  the Secret's password and its roles. Its other roles, its sessions and anything that
  refers to its id are lost, so prefer setting the password.

**Turning them on or off.** The three operator users follow
`keycloak.defaultUsers.enabled` (`true` only in `environment/default.yaml`), `tenant-admin`
follows `keycloak.tenantAdmin.enabled` (default `true`). Set the value in the
environment's file (`environment/<environment>.yaml`). Turned off, neither the realm
import nor the upgrade creates the users and their Secrets are not rendered; users that
exist already stay in the realm until an administrator deletes them.

**Who can read these passwords.** The Secrets `credential-iff-*` of the default users
and `tenant-admin`, and the client Secrets `keycloak-client-secret-xana*`, are readable in
namespace `iff` by:

* cluster administrators, and every subject bound to Kubernetes' `admin` or `edit` role
  in the namespace;
* the ServiceAccount `kms-deployer` (its Role may `get` and `list` every Secret of the
  namespace) and the ServiceAccount `beamservices-operator` (bound to `cluster-admin`);
* Velero: the Secrets carry the label `velero-backup: "true"`, which the platform's
  Velero Schedule selects, so every backup holds them as they are, and whoever reads the
  backup bucket reads the passwords. That includes `tenant-admin`'s one-time password
  in a backup taken before its first sign-in: the password no longer works once
  `tenant-admin` has set an own one, unless Keycloak's database is restored from a
  backup of that time too. The label stays on `credential-iff-tenant-admin`, so that a
  restore brings back the Secret that matches the restored realm; protect the backup
  bucket like the namespace's Secrets, which it holds anyway (the master realm's admin
  and the client secrets among them).

An installation that does not want standing passwords with data rights leaves
`keycloak.defaultUsers.enabled` off; `tenant-admin`'s password works only once (below).

**The first sign-in of `tenant-admin`.** Its password from the Secret is temporary:
sign in at XANA (which uses Keycloak's login page through the client `xana-operator`)
or at Keycloak's account console `http://keycloak.local/auth/realms/iff/account/`, and
Keycloak asks for a new password (required action `UPDATE_PASSWORD`). Then XANA or the
console opens. After that the Secret's value no longer works, which is intended. A password grant (for example a
token from `scorpio` with `grant_type=password`) is refused with "Account is not fully
set up" until the new password is set.

**The one-time password does not expire by itself**: until the first sign-in, whoever can
read `credential-iff-tenant-admin` can sign in first and become the superuser. So:

* every upgrade, while `tenant-admin` still has `UPDATE_PASSWORD`, logs
  `WARNING user tenant-admin: one-time password not used yet (user created <date>); …`:
  sign in now, or issue a new one-time password (below);
* the first upgrade after `tenant-admin` set an own password empties the Secret's
  `password` and adds the key `status`
  (`used: tenant-admin set an own password; this Secret holds no password`), and logs
  `Secret credential-iff-tenant-admin: one-time password removed, it was used`. Later
  upgrades keep the Secret as it is. Only the Job's container `tenant-admin-secret` may
  change it: its Kubernetes token may `get` and `patch` this one Secret, and it holds no
  Keycloak credential; the Job's container that talks to Keycloak has no Kubernetes token;
* an empty password never creates `tenant-admin`: if the user was deleted, the upgrade
  logs `user tenant-admin: missing, not added: Secret credential-iff-tenant-admin holds no
  password (its one-time password was used); delete the Secret and upgrade for a new one`.

**Resetting `tenant-admin`'s one-time password**, when it expired or is no longer
known:

* **Issue a new one-time password** in its Secret: delete the Secret and upgrade
  (`kubectl -n iff delete secret credential-iff-tenant-admin`, then the platform's
  `helmfile apply`). The upgrade generates a new password into a new Secret; if
  `tenant-admin` does not exist, the Job creates it with that password and
  `UPDATE_PASSWORD`. If it exists, set the new password as its temporary password, in
  the admin console or with `kcadm.sh` as follows.
* In the admin console (step 1), realm `iff`: *Users* → `tenant-admin` → *Credentials*
  → *Reset password*, enter the password with *Temporary* on; Keycloak adds the
  required action `UPDATE_PASSWORD`.
* Or with `kcadm.sh` in the Keycloak pod, the passwords on stdin as for the default users
  above (the Job never resets it). `"temporary": true` makes Keycloak add
  `UPDATE_PASSWORD`:

  ```
  ADMIN_USER=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.username}' | base64 -d)
  ADMIN_PASSWORD=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.password}' | base64 -d)
  ONE_TIME_PASSWORD=$(kubectl -n iff get secret/credential-iff-tenant-admin -o jsonpath='{.data.password}' | base64 -d)
  { printf '%s\n' "${ADMIN_PASSWORD}"
    printf '{"type": "password", "value": "%s", "temporary": true}\n' "${ONE_TIME_PASSWORD}"
  } | kubectl -n iff exec -i keycloak-0 -- sh -c '
    read -r admin_password
    kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
    KC_CLI_PASSWORD="${admin_password}" /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config \
      --server http://localhost:8080/auth --realm master --user "$1" &&
    id=$(kc get users -r iff -q username=tenant-admin -q exact=true --fields id --format csv --noquotes) &&
    kc update "users/${id}/reset-password" -r iff -f -
    rm -f /tmp/kcadm.config' sh "${ADMIN_USER}"
  ```

  If you chose another password instead, write it to the Secret, so that the next
  administrator finds it:
  `kubectl -n iff patch secret credential-iff-tenant-admin -p '{"stringData":{"password":"<new one-time password>"}}'`
  (and, if the Secret holds a `status`, remove it with
  `kubectl -n iff patch secret credential-iff-tenant-admin --type json -p '[{"op":"remove","path":"/data/status"}]'`).

The user then signs in once with it and sets an own password, as at the first sign-in;
the next upgrade removes the password from the Secret again.
A user locked by too many wrong passwords is unlocked as in
[Realm security settings](#realm-security-settings) (*Locked users*).

## Roles and how to get them

The chart creates these roles in realm `iff` by default, on a new platform through the
realm import and on an upgraded one through the post-upgrade Job
`keycloak-xana-identity`, which only adds what is missing (OpenSpec capability
`contracts/platform-identity`):

| Role | Where | Allows |
|---|---|---|
| `Factory-Admin` | client roles on `scorpio` and on `fuseki` | read and change the factory's data |
| `Factory-Reader` | client roles on `scorpio` and on `fuseki` | read the factory's data |
| `Subscriber` | client role on `scorpio` | create, update and delete the broker's subscriptions; changes no entity. `Factory-Reader` alone may not subscribe |
| `kms-admin` | realm role | deploy and undeploy KMS packages (XANA shows it as *KMS deployer*) |
| `Tenant-Admin` | realm role | manage the realm's users in XANA. No token carries a data right because of it, but through XANA its holder creates users with `Factory-Admin`, `Factory-Reader` or `kms-admin`, so it is as strong as those roles |

`Factory-Writer` exists on `scorpio` too, but neither the broker nor XANA checks it.
`kms-admin`, which XANA's KMS deploy checks, used to be created by hand; the chart creates
it now, on new and on upgraded platforms.

**The first superuser** is `tenant-admin` (see [Default users](#default-users)): it holds
only `Tenant-Admin`, and its password from `credential-iff-tenant-admin` is a one-time
password. On a new platform `realm_user` is no superuser; on a platform installed before
`tenant-admin` existed it keeps `Tenant-Admin` until an administrator removes it.

**Giving roles in XANA.** Signed in to XANA as a `Tenant-Admin`, open *Users*: create a
user (XANA shows a temporary password once; the user sets an own password at the first
sign-in) and give it *Factory-Admin*, *Factory-Reader* or *KMS deployer*. XANA gives
the factory roles on both `scorpio` and `fuseki`. It never gives `Tenant-Admin`: only an
administrator does, by hand.

**Giving roles by hand** in Keycloak's admin console (step 1), realm `iff`:

1. *Users* → *Add user*, then *Credentials* → *Set password* (with *Temporary* on, the
   user changes it at the first sign-in).
2. *Role mapping* → *Assign role* → *Filter by clients*: `scorpio` `Factory-Reader`
   and `fuseki` `Factory-Reader` (or both `Factory-Admin`).
3. For KMS deploy or user management: *Assign role* → *Filter by realm roles*:
   `kms-admin` or `Tenant-Admin`.
4. Check: a token of the user for client `scorpio` (step 4 above) carries the roles,
   and the user reads an entity via `ngsild.local`.

**XANA's clients.** The chart creates three confidential clients for XANA-AI-PDT:
`xana` and `xana-user-admin` with service accounts only, and `xana-operator` for
operators' sign-in. XANA's chart reads their Secrets in namespace `iff`:

| Client | Secret (keys `CLIENT_ID`, `CLIENT_SECRET`) | Rights |
|---|---|---|
| `xana` | `keycloak-client-secret-xana` | `scorpio` `Factory-Reader` and `Subscriber`: automatic diagnostic runs, and the subscriptions of live updates and machine events. Its tokens also carry the audience `mqtt-broker` (mapper `mqtt-broker-audience`, as on `scorpio`), so the MQTT broker accepts them, with what the MQTT bridge grants every `Factory-Reader`: subscribing to the realm's SparkplugB topics, not publishing there |
| `xana-user-admin` | `keycloak-client-secret-xana-user-admin` | `realm-management` `manage-users` only: user management. Not `view-clients`, which in Keycloak 25 reads every client's secret; XANA finds the roles it gives through the user's available role mappings instead |
| `xana-operator` (value `keycloak.xanaOperator.client`) | `keycloak-client-secret-xana-operator` | no rights of its own: XANA signs operators in at Keycloak's login page with the authorization code flow and PKCE (`S256`); no password grant, no implicit flow, no service account. An operator's access token carries what an operator's `scorpio` token carries for XANA and the platform: the user's `Factory-Admin`, `Factory-Reader` and `Subscriber` on `scorpio`, `Factory-Admin` and `Factory-Reader` on `fuseki`, the realm roles `Tenant-Admin` and `kms-admin`, the audience `mqtt-broker`, the PostgREST claim `role`, the IFRIC claims, name and e-mail; no other role (`fullScopeAllowed` off) and never an offline token (`offline_access` is no scope of the client), so the realm's session limits end an operator's session |

**What `xana-user-admin`'s secret allows.** `manage-users` is Keycloak's right to manage
every user of the realm, not only those XANA shows. Whoever holds the secret can:

* give its own service account, or a user it creates, any data role (`Factory-Admin` on
  `scorpio` and `fuseki`, `Subscriber`, `kms-admin`);
* reset the password of any user, every operator, the `Tenant-Admin` holders and
  `realm_user` included, and sign in as them;
* create users and groups, put users in groups (the service accounts of `xana` and
  `xana-user-admin` included), give users `Tenant-Admin` or `manage-users`, and disable or
  delete users, among them the service-account users of `xana` and of the other clients.

It cannot: become a realm administrator, change clients, roles or realm settings, read or
regenerate a client secret, impersonate a user, or read the realm's events. Keep the
Secret as private as an administrator's password. Who stops which part:

| Guarantee | From |
|---|---|
| no `realm-management` role it does not hold (`realm-admin`, `manage-realm`, `manage-clients`, `view-clients`, `view-realm`, `impersonation`, `view-events`), no impersonation, no client, role or realm change, no client secret, no events, no password on a service-account user | Keycloak, on every call |
| the service accounts of `xana` and `xana-user-admin` hold exactly their roles: every other role is removed and named in the Job's log (`client <client>: service account lost <client>/<role>, which it must not hold`); they are in no group, since a group's roles are its members' (`client <client>: service account left group <path>, which it must not be in`); afterwards their effective roles, composites included, must be exactly what their roles and the realm's default role imply, or the upgrade fails with `ERROR client <client>: …` naming each difference; a disabled service-account user stays disabled, with a warning | the upgrade Job, on every upgrade only: between a grant and the next upgrade the extra role works |
| a user created or changed through XANA gets only `Factory-Admin`, `Factory-Reader` (both on `scorpio` and `fuseki`) or `kms-admin`; XANA leaves service accounts, holders of `realm-management` roles (`realm_user`), `Tenant-Admin` holders and the signed-in operator alone | XANA, for requests through XANA only |
| who gave which role to whom | the realm's administration events (below), for every caller; XANA's own record for requests through XANA |

**After a leak** of `xana-user-admin`'s secret: set a new secret on the client (*Rotating
a client secret*, below) and redeploy XANA; upgrade the platform, so that the service
accounts lose any extra role and group; read the administration events
(`GET /auth/admin/realms/iff/admin-events`, or *Events* → *Admin events* in the admin
console) for users created, changed or given roles by the client `xana-user-admin`, and
undo them: delete users it created, remove roles it gave, reset passwords it set.

**`xana-operator`'s redirect URIs.** Keycloak redirects only to the exact URIs of
`keycloak.xanaOperator.redirectUris` (XANA's callback) and, after a sign-out, of
`keycloak.xanaOperator.postLogoutRedirectUris`. The rendering of the platform fails,
naming the value and the URI, for a URI that is not absolute, has a `*` anywhere or a
fragment (`#`), for a post-logout URI `+` (Keycloak's "the redirect URIs"), and for plain
`http` unless `keycloak.xanaOperator.allowHttpRedirectUris` is `true`, which only the
local environment sets, and for a URI not of the strict form
`https://<host>[:<port>][/<path>]`: a host of letters, digits, `.` and `-`, a path of
letters, digits, `-`, `.`, `_`, `~`, `/` and percent-encodings (`%2F`), no query, no
quote, blank or other character. `keycloak.xanaOperator.loginTheme` takes lower-case
letters, digits and `-` only. A mistake in the values fails the deployment instead of
weakening the client. The client has no web origins: XANA's backend exchanges the code,
and the browser never calls Keycloak's token endpoint across origins. The local
environment (`environment/default.yaml`) sets `http://xana.local/api/auth/callback` and
`http://xana.local/`. Every other environment has none, so no operator can sign in
through the client until its environment file sets XANA's URIs, for example:

```yaml
keycloak:
  xanaOperator:
    redirectUris:
      - https://xana.example.com/api/auth/callback
    postLogoutRedirectUris:
      - https://xana.example.com/
```

The upgrade sets the client's flows, PKCE, redirect URIs, web origins (none), role scope,
scopes and login theme to these values on every run, also over a change in the admin
console: a scope mapping or a protocol mapper added by hand is removed, and each mapper of
the chart gets its configured config back, each named in the Job's log. It never changes
the client's secret.

Keycloak enforces PKCE; the rest of a safe sign-in is XANA's part (contract *XANA signs
operators in safely*, implemented in XANA-AI-PDT's `operator-sessions`): a fresh,
unguessable `state` per authorization request, bound to the browser's session and checked
before the code is exchanged; a fresh `nonce`, checked in the ID token; a fresh PKCE
verifier (`S256`); and the code exchanged only by XANA's backend.

**`xana-operator`'s login theme.** An operator who signs in to XANA sees Keycloak's
pages in the login theme `xana` (`Keycloak/themes/theme/xana`, built into the platform's
Keycloak image): XANA's colours, mark and wordmark, light or dark by the browser's
setting, the title "Sign in to XANA", and on the page for a temporary password "Set
your own password to continue to XANA". It covers every page of a sign-in through the
client: the sign-in form, the new-password page, the error, information and
expired-sign-in pages and the sign-out confirmation; it shows no "forgot password" or
"register" link, since the realm allows neither, and loads nothing from outside
Keycloak. Only `xana-operator` has it, through its client attribute `login_theme`; the
realm's theme stays `fusion`, so Keycloak's consoles, Alerta and every other client look
as before. The value is `keycloak.xanaOperator.loginTheme` (default `xana`):

```yaml
keycloak:
  xanaOperator:
    loginTheme: ""        # off: the realm's theme fusion
    # loginTheme: keycloak  # or another login theme of the Keycloak image
```

The next upgrade sets it (also over a change in the admin console, *Clients* →
`xana-operator` → *Login settings* → *Login theme*). To look at the pages, see
`Keycloak/xana-theme-screenshots.mjs`.

**Rotating a client secret:** set a secret of your choice on the client, not with
*Regenerate* in the admin console: Keycloak stores a regenerated secret in clear in its
administration event, readable for 30 days by whoever reads those events, while the
event of a secret that is set holds no secret. Here for `xana`, the new secret and the
admin's password on stdin, never as an argument:

```
ADMIN_USER=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.username}' | base64 -d)
ADMIN_PASSWORD=$(kubectl -n iff get secret/keycloak-initial-admin -o jsonpath='{.data.password}' | base64 -d)
NEW_SECRET=$(head -c 24 /dev/urandom | base64 | tr -d '/+=')
{ printf '%s\n' "${ADMIN_PASSWORD}"
  printf '{"secret": "%s"}\n' "${NEW_SECRET}"
} | kubectl -n iff exec -i keycloak-0 -- sh -c '
  read -r admin_password
  kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
  KC_CLI_PASSWORD="${admin_password}" /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.config \
    --server http://localhost:8080/auth --realm master --user "$1" &&
  id=$(kc get clients -r iff -q clientId="$2" --fields id --format csv --noquotes) &&
  kc update "clients/${id}" -r iff -f -
  rm -f /tmp/kcadm.config' sh "${ADMIN_USER}" xana
printf '{"stringData": {"CLIENT_SECRET": "%s"}}' "${NEW_SECRET}" \
  | kubectl -n iff patch secret keycloak-client-secret-xana --patch-file /dev/stdin
```

then redeploy XANA so that it reads the new one. `update clients/<id> -f -` without
`--merge` sends only the secret, and Keycloak keeps the client's other settings.

## Own account: changing a password

Every user of realm `iff` changes their password in Keycloak's account console,
`http://keycloak.local/auth/realms/iff/account/` (with the platform's host name): *Account
security* → *Signing in* → *Update*. A user with a one-time password is asked for a new one at
their first sign-in, there or at XANA.

* Changing the password does not sign out the machines a user has onboarded. Ticking **Sign out
  from other devices** does: each of them must then be onboarded again. Tick it when someone else
  may know the password.
* Name, e-mail and user name are shown and cannot be changed there. An administrator changes them
  in Keycloak's admin console, and a client with `manage-users` through the admin API.
* Users cannot end sessions, link other accounts or delete their account. An administrator ends
  one session, also a machine's, in the admin console: the user → *Sessions*.

**Second factors and passkeys** are off. An installation that wants them lists Keycloak's actions in
the value `keycloak.account.secondFactors`, for example `[CONFIGURE_TOTP]` for one-time codes; the
others are `CONFIGURE_RECOVERY_AUTHN_CODES`, `webauthn-register` and
`webauthn-register-passwordless`. Users can then set up and remove the listed ones. **A user with a
one-time code cannot onboard devices**: `get-onboarding-token.sh` signs in with the password alone,
which Keycloak then refuses. Onboard with a user of its own that has no second factor.

**On an upgrade** the Job `keycloak-xana-identity` sets all this on an existing realm:

* It switches second factors and passkeys off unless the installation lists them. A user who has
  one keeps it and is still asked for it; an administrator removes it in the admin console.
* The realm's default role no longer implies `manage-account`. A user to whom that role was given
  directly keeps it; it has no effect in the console. Give it to a user whose own tool manages their
  account through Keycloak's account API.
* Attributes an installation has added to the user profile stay as they are.

## Realm security settings

The chart sets these security settings of realm `iff` (OpenSpec capability
`helm/keycloak-realm-security`). Each is a value under `keycloak.realmSecurity` in
`values.yaml.gotmpl`, and an installation overrides any of them in its state values,
for example `keycloak.realmSecurity.sessions.ssoSessionIdleTimeout: 3600`:

| Value | Default | Keycloak setting |
|---|---|---|
| `events.enabled` | `true` | record user events (*Realm settings* → *Events*) |
| `events.expirationSeconds` | `2592000` (30 days) | how long user events are kept |
| `events.types` | `LOGIN`, `LOGIN_ERROR`, `LOGOUT`, `LOGOUT_ERROR`, `CODE_TO_TOKEN_ERROR`, `REFRESH_TOKEN_ERROR`, `CLIENT_LOGIN_ERROR`, `UPDATE_PASSWORD`, `UPDATE_PASSWORD_ERROR`, `RESET_PASSWORD`, `RESET_PASSWORD_ERROR`, `SEND_RESET_PASSWORD`, `UPDATE_EMAIL`, `UPDATE_PROFILE`, `UPDATE_TOTP`, `REMOVE_TOTP`, `EXECUTE_ACTIONS`, `IMPERSONATE`, `DELETE_ACCOUNT` | the user events recorded; successful refreshes and client sign-ins are left out, since devices and services make them every few minutes |
| `events.adminEnabled` | `true` | record administration events |
| `events.adminEventsDetailsEnabled` | `true` | store the request's representation in administration events, so that a role mapping's event names the role; Keycloak strips passwords and client secrets from it (a regenerated client secret is the exception, see *Rotating a client secret*) |
| `events.adminEventsExpiration` | `2592000` (30 days) | how long administration events are kept (the realm attribute `adminEventsExpiration`; without it they are kept forever) |
| `sessions.ssoSessionIdleTimeout` | `28800` (8 hours) | an interactive sign-in session ends after this time without use |
| `sessions.ssoSessionMaxLifespan` | `86400` (24 hours) | and after this time at most |
| `offlineSessions.idleTimeout` | `2592000` (30 days) | an offline token (a device's, or a tool's from a password sign-in) ends after this time without use |
| `offlineSessions.deviceMaxLifespan` | `31536000` (365 days) | a device's offline token ends this long after the onboarding; also the realm's maximum, so no client can have a longer one |
| `offlineSessions.maxLifespan` | `2592000` (30 days) | the same for every other client |
| `bruteForce.enabled` | `true` | brute-force detection |
| `bruteForce.permanentLockout` | `false` | lockouts are always temporary |
| `bruteForce.failureFactor` | `10` | failed sign-ins before a user is locked |
| `bruteForce.waitIncrementSeconds` | `60` | the first lockout, growing with further failures |
| `bruteForce.maxFailureWaitSeconds` | `900` (15 minutes) | the longest lockout |
| `bruteForce.maxDeltaTimeSeconds` | `43200` (12 hours) | after this time the failures are forgotten |
| `bruteForce.quickLoginCheckMilliSeconds` | `1000` | two failures closer than this … |
| `bruteForce.minimumQuickLoginWaitSeconds` | `60` | … lock the user for this long |
| `bruteForce.maxTemporaryLockouts` | `0` | no effect while `permanentLockout` is `false`; pinned so that turning permanent lockout on has a defined meaning: with `0` the first lockout is permanent (the user is disabled until an administrator enables it), with `n` the user is locked temporarily `n` times and then permanently |

Remember-me stays off. The maximum of an offline token counts from the sign-in, and no
refresh extends it: a device must be onboarded again (`NgsildAgent/README.md`) before its
365 days are over, and its log warns from 30 days before. A tool signs in with its password
again. Events are in Keycloak's admin console under *Events*,
or `GET /auth/admin/realms/iff/events` and `…/admin-events`.

**What the events hold, and who reads them.** A user event holds the time, type, client,
user id (for a user that exists), IP address, session id and details. A failed sign-in
(`LOGIN_ERROR`) holds the attempted username also when no such user exists (error
`user_not_found`), so a password typed into the username field is stored for 30 days. No
event holds a password. An administration event holds the administrator's realm,
client, user id and IP address, and the request's representation: names and e-mail
addresses of users, the roles given; Keycloak leaves passwords and client secrets out,
except the secret of the admin console's *Regenerate*. Both kinds are kept 30 days. They
are read through the admin console or the admin API by users of realm `iff` with
`realm-management`'s `view-events` (part of `realm-admin`) and by the master realm's
administrators; `xana-user-admin` and `realm_user` cannot. The `jboss-logging` listener
also writes user events to Keycloak's log, so whoever reads the Keycloak pod's log reads
them there.

**Upgrading a platform.** The realm import applies only to a new realm. On an existing
one the post-upgrade Job `keycloak-xana-identity` sets these settings to the configured
values on every upgrade, also where they were changed by hand in the admin console:
change the values instead. The realm's other settings and its event listeners stay as
they are. Platforms installed before this change had sessions of 10 years, no events and
no brute-force protection, so after the upgrade:

* Users who sign in at Keycloak's login page must sign in again after 8 hours without use
  and after 24 hours: Keycloak's account and admin consoles, Alerta's sign-in, and
  XANA's operators if XANA signs them in there. Alerta keeps its own token after the
  sign-in, so a signed-in Alerta user is asked again only at the next sign-in.
* A default user or `tenant-admin` that existed before the upgrade keeps its password,
  so the password in its Secret may not work: see *When a Secret's password does not
  apply* in [Default users](#default-users), and the Job's log
  (`kubectl -n iff logs job/keycloak-xana-identity --all-containers`).
* The service accounts of `xana` and `xana-user-admin` hold exactly their roles after
  every upgrade; a role given to them by hand is removed, and the log names it.
* Offline tokens older than the maximum end with the upgrade: those of devices onboarded
  more than 365 days ago, and those of other clients (`scorpio`, `alerta-ui`, …) more than
  30 days after the sign-in. List them **before** the upgrade, with other limits in days
  as arguments:

  ```bash
  ./list-offline-sessions.sh 365 30
  ```

  Onboard the devices it names again, or set a longer `offlineSessions.deviceMaxLifespan`
  first. Younger offline tokens stay valid: NgsildAgent uses the password only once, at
  onboarding, and refreshes from then on.
* Every token names its user by id (claim `sub`): the Job adds the client scope `basic` to
  each client that lacks it, also to clients made by hand.
* Not affected: service
  accounts (`ngsild-updates`, `kms-deployer`, `xana`, `xana-user-admin`, `fuseki`),
  which use client credentials and get no refresh token. No platform component uses a
  password grant with a refresh.

**Locked users.** After 10 wrong passwords within 12 hours a user is locked for 60 seconds,
longer with further failures, up to 15 minutes; even the right password is refused
meanwhile. Anyone who knows a username can cause this, so the lockout is never
permanent. Accounts that sign in with a password and can be locked: the users devices
are onboarded with (`NgsildAgent/util/get-onboarding-token.sh`; a script that repeats it
with a wrong password locks the user, the running agent does not), `realm_user` (used by
the end-to-end tests and tools with the password from its Secret), and every operator.
The default users and `tenant-admin` ([Default users](#default-users)) can be locked
the same way. Service accounts sign in with client secrets and are not locked. To end a
lockout at once:

* in the admin console, realm `iff`: *Users* → the user → switch off *Temporarily locked*;
* through the admin API with an admin token (step 1):
  `DELETE /auth/admin/realms/iff/attack-detection/brute-force/users/<user id>` for one
  user, `DELETE /auth/admin/realms/iff/attack-detection/brute-force/users` for all.


# Other Installation Options (Hosted K8s cluster)

1. Activate your Kubernetes cluster and install `kubectl` (`kubens` is also recommended) on your local machine.

   * Install an ingress controller, in case of K3s it is traefik, in other cases, install nginx ingress controller. [Instructions here.](https://kubernetes.github.io/ingress-nginx/deploy/#quick-start)
   * Edit you /etc/hosts file to make sure that `keycloak.local`, `alerta.local` and `ngsild.local` point to the ingress IP of your kubernetes cluster.
   * Make sure that the Pods within your Kubernetes cluster can resolve keycloak.local, if not check if you need to modify local DNS. See test/setup-local-ingress.sh script for example.
   * Keep the clocks of the nodes synchronised (NTP, as Kubernetes distributions do by default). The order of a deletion and a re-creation in the validation and the history rests on the database's clock and the context broker's clock agreeing to within a few milliseconds (KafkaBridge/README.md, "The time of a change").

3. Install helm with diff plugin, helmfile 0.149.0 and bats in machine from where you are installing Digital Twin PDT:

   ```
   cd helm

   # helm v3.10.3
   wget https://get.helm.sh/helm-v3.10.3-linux-amd64.tar.gz
   tar -zxvf helm-v3.10.3-linux-amd64.tar.gz
   sudo mv linux-amd64/helm /usr/bin/helm

   # helm-diff plugin
   helm plugin install https://github.com/databus23/helm-diff

   # helmfile v0.149.0 in helm directory
   wget https://github.com/helmfile/helmfile/releases/download/v0.149.0/helmfile_0.149.0_linux_amd64.tar.gz
   tar -zxvf helmfile_0.149.0_linux_amd64.tar.gz
   chmod u+x helmfile

   # yq install v4.45.2
   sudo wget https://github.com/mikefarah/yq/releases/download/v4.45.2/yq_linux_amd64 -O /usr/local/bin/yq &&\
   sudo chmod +x /usr/local/bin/yq

   # Install bats version 1.9.0
   wget https://github.com/bats-core/bats-core/archive/refs/tags/v1.9.0.tar.gz
   tar -zxvf v1.9.0.tar.gz
   sudo ./bats-core-1.9.0/install.sh /usr/local
   rm -rf v1.9.0.tar.gz bats-core-1.9.0
   (cd ../test/bats && bash ./prepare-test.sh)
   ```
4. Check if your kubernetes cluster already have cert-manger operator installed or not. You can do similar check to other operator as well as sometime hosted kubernetes may have these operators. eg. like below
   ```
   $ kubectl get namespace cert-manager 
   NAME           STATUS   AGE
   cert-manager   Active   22d
   ```
   If already installed remove/comment  cert-manager operator (other operators) installation in install_operator.sh and  uninstall_operator.sh. Also you can remove from helmfile.yaml
5. (OPTIONAL) Deploy secrets for industry fusion registry if you are going to use a private docker registry

   ```
   kubectl -n iff create secret docker-registry regcred --docker-password=<password> --docker-username=<username> --docker-server=https://index.docker.io/v1/
   ```
## Installation Script
The installation script is located in the `../test` directory. It provides several installation options:
```
Usage: install-platform.sh [-t label] [-c command] [-e environment] [-olsv] <command>
-t:    Define label to apply
-o:    offline installation
-l:    local installation (for test & debug)
-c:    command: apply|sync|all|show|destroy|opinst|opuninst
-e:    helmfile environment (profile) of helm/helmfile.yaml, e.g. default or
       highthroughput; default: $HELMFILE_ENVIRONMENT, else default
-v:    verbose output

```
`-e` picks the profile (see [High-throughput profile](#high-throughput-profile)). The script checks the name against the environments of `helmfile.yaml` before it installs anything, and exports it as `HELMFILE_ENVIRONMENT`, so every helmfile call of the run uses it.

The environments are `default` (a local platform), `production`, `oep` (a hosted cluster of the Open Edge Platform, see `wiki/setup/oep-setup.md`), `highthroughput` and `highthroughput-ci`. Each one is a list of files from `environment/`, the same in `helmfile.yaml` and `helmfile-shacl.yaml`. A value a template reads must be set in every environment: `test/bats-unit/helm-environments.bats` renders all releases of every environment, and fails on a missing value or on a file in `environment/` that no environment uses. `production` and `oep` serve every component from one host by path, except Fuseki, whose ingress takes a host of its own (`fuseki.externalHostname`, with a DNS entry).

**Warning: the environment `default` is the local one.** Without `-e` (and without `HELMFILE_ENVIRONMENT`), helmfile uses `environment/default.yaml`, which turns on the default users with standing passwords and data rights (`keycloak.defaultUsers.enabled`, see [Default users](#default-users)) and allows plain `http` redirect URIs for XANA's sign-in (`keycloak.xanaOperator.allowHttpRedirectUris`). A production installation must run with `-e <environment>` of its own (for example `-e production`), on every install and upgrade, and every `helmfile` call outside the script with `-e` or `HELMFILE_ENVIRONMENT` as well.

With the `-c` option it can either 
* install `all` by using `-c all`
* install dedicated sub parts by using `-c apply` and additional tag e.g.
   * `-t order=first` installs first part
   * `-t order=second` installs second part
   * `-t order=third` installs third part
   * `-t app=velero` installs velero
   * `-t app=keycloak` installs keycloak
   * etc
* destroy dedicated sub parts by using `-c destroy` and tags, e.g
   * `-t order=first` installs first part
   * `-t app=velero` installs velero
   * etc
* install operators by using `-c opinst`
* destroy operators by using `-c opuninst`

Example 1:
```
bash ./install-platform.sh -c apply -t order=third
```
installs third subpart of platform from external repositories.

Example 2:
```
bash ./install-platform.sh -l -c apply -t order=first
```
installs first subpart where iff specific images are pulled locally and all other images are pulled from external repositories.

## Install with Dockerhub Access

The nightly builds and releases can be found at [Dockerhub](https://hub.docker.com/u/ibn40). Nightlies stay there for 30 days, the releases from `v0.9` on for good.

To install a release, check out its tag. The file `.env` of that commit names the same tag (`DOCKER_TAG`), so the installation pulls the images of that release:

      git checkout v1.0.0
      (cd ../test && bash ./install-platform.sh -c all)

To install a nightly, set `DOCKER_TAG` in `.env` to its tag, `nightly-<YYYY-MM-DD>`, in a checkout of `main` of that day.

## Install with Airgap Mode

The Airgap mode works with a locally setup Kubernetes as described [here](#building-and-installation-of-platform-locally) 
Then download all the containers and github repositories locally:

```
(cd ./airgap-deployment && REGISTRY=k3d-iff.localhost:12345 bash ./prepare-airgap.bash)
```
After that, the offline and local deployment works as follows:

```
(cd ../test && bash ./install-platform.sh -lo -c all)
```



## Configure Keycloak.local dns

This is normally done by the platform installation scripts. However, dependent on K8s version, it needs to be done manually. For Keycloak to run properly, it needs to reach keycloak.local (or the defined external keycloak name) from inside of the K8s cluster.


First, find out which node in k3s is used as ingress ip by using `kubectl -n iff get ingress/keycloak-ingress -o jsonpath={".status.loadBalancer.ingress[0].ip"}`

Say the determined IP-address is `172.27.0.2`. Then k8s internal, the keycloak.local has to be mapped to this IP. To do that, edit the coredns configmap of kubesystem:
`kubectl -n kube-system edit cm/coredns`

```
 NodeHosts: |
    172.27.0.1 host.k3d.internal
    172.27.0.2 <your cluster name>
    172.27.0.2 keycloak.local # <= add here the keycloak.local entry
```

restart the `coredns` pod in `kube-system` namespace. Then start a test busybox and make sure you can ping

```
 kubectl -n iff run -i --tty --rm debug --image=busybox --restart=Never -- sh
 If you don't see a command prompt, try pressing enter.
/ # ping keycloak.local
PING keycloak.local (172.27.0.2): 56 data bytes
64 bytes from 172.27.0.2: seq=0 ttl=64 time=0.035 ms
64 bytes from 172.27.0.2: seq=1 ttl=64 time=0.032 ms
64 bytes from 172.27.0.2: seq=2 ttl=64 time=0.032 ms

```

## Upgrading the Platform

An upgrade brings every part of the platform to a new `mainVersion`. The operators are not part of
`helmfile.yaml`, and the Flink operator's image also holds Core Services
(`FlinkOperatorWithCoreServices`, run from `file:///app/CoreServices.jar`): without its own step,
Core Services keeps running the old code behind healthy pods (#1533).

1. In a checkout of the new version, whose `.env` names it (`DOCKER_TAG`), upgrade the Flink
   operator: `bash install_operators.sh flink`, with the environment of the installation (for example
   `LOCAL=true` or `OFFLINE=true`). It upgrades the operator's release to the new image, waits until its webhook
   answers, and restarts Core Services with a new restart nonce, so that its job is submitted again
   from the new jar.
2. If the new version brings another Keycloak version (from a platform with Keycloak 25, such as
   v0.10, to Keycloak 26.8), do steps 1 to 4 of
   [Keycloak on Upgrade and Rollback](#keycloak-on-upgrade-and-rollback) now, before the other charts:
   list the sign-ins the new limits end, dump Keycloak's database, run
   `bash install_operators.sh keycloak` and `./helmfile -l app=keycloak apply`, and check the log of
   the Job `keycloak-xana-identity`. Then go on here with step 3. Check the Keycloak version that
   runs now with `kubectl -n iff get keycloak keycloak -o jsonpath='{.spec.image}'`.
3. Fetch Velero's chart and its CRDs, which `helmfile.yaml` takes from the checkout:
   `bash install_operators.sh velero`.
4. Upgrade the charts with the same environment and `--set` options as at the installation and the
   new `mainVersion`: `./helmfile sync`.
5. Deploy the validation again, as after an installation.
6. Check:
   - the operator runs the new version:
     `kubectl -n iff get deployment flink-kubernetes-operator -o jsonpath='{..image}'`;
   - Core Services runs a new job: `kubectl -n iff get flinksessionjob core-services-job
     -o jsonpath='{.status.jobStatus.jobId} {.status.jobStatus.state}'` shows another job id than
     before step 1, and `RUNNING`.

## Kafka Topics on Upgrade and Uninstall

Each platform topic belongs to one release. `sql-core` owns the KafkaTopics `iff.alerts`, `iff.alerts.bulk`, `iff.ngsild-updates` and `iff.ngsild.attributes-insert` (Kafka topic `iff.ngsild.attributes_insert`). `kafka-bridges` owns `iff.ngsild.public.entity`, `iff.ngsild.attributes` and `iff.ngsild.entities`; the retention of `iff.ngsild.entities` is `kafkaBridge.debezium.entityTopicRetention`. A validation (the `shacl` release) declares only its own topics. Every upgrade renders the platform topics, so a topic config changed in the values reaches the existing topic.

The platform topics carry `helm.sh/resource-policy: keep`: helm never deletes them, not even on `helmfile destroy` of their release, because other components read them. To remove them, delete the KafkaTopics by their resource name while Kafka still runs, before destroying the `kafka` release, e.g. `kubectl -n iff delete kafkatopic iff.alerts iff.alerts.bulk iff.ngsild-updates iff.ngsild.attributes-insert`. Once Kafka is gone, Strimzi can no longer remove its finalizer from them.

### Platforms installed before this ownership

On such a platform `iff.ngsild.attributes` may be owned by `sql-core`, `iff.ngsild.entities` by the `shacl` release, and a topic of `sql-core` by no release at all. Before it syncs `kafka-bridges`, `sql-core` or `shacl`, helmfile runs `adopt-kafka-topics.sh` (a presync hook in `helmfile.yaml` and `helmfile-shacl.yaml`): it hands each existing KafkaTopic to its owner and sets `keep` on it, so that the owner's upgrade adopts it and the former owner's upgrade doesn't delete it. `make flink-deploy` goes through that hook.

helm uninstall reads the resource policy from the release's stored manifest, not from the live KafkaTopic, so uninstalling a release that still has an old manifest deletes the topic even after the hook handed it over. Upgrade `sql-core` and `kafka-bridges` with `helmfile apply` before you destroy either of them. `make flink-undeploy` refuses to destroy a validation deployed before this ownership (`check-release-keeps-topics.sh`), because its manifest still declares `iff.ngsild.entities` without `keep`: redeploy it first with `make flink-deploy`, then undeploy it. `helmfile -f helmfile-shacl.yaml destroy` alone doesn't check; run `bash ./check-release-keeps-topics.sh iff shacl iff.ngsild.entities` before it.

Rolling `sql-core` or `shacl` back (`helm rollback`) to a revision from before this ownership is not supported: helm fails with `no KafkaTopic with the name … found`. To go back to older charts, run `helmfile apply` from the older checkout instead. That is an upgrade, and the `keep` on the live KafkaTopics stops it from deleting the topics the older charts leave out. A validation from an older checkout declares `iff.ngsild.entities` again: its `make flink-deploy` deletes the platform's entity topic and recreates it under the `shacl` release, as it did before this ownership.

## Debezium on Upgrade and Rollback

Kafka Connect runs two Debezium connectors, `entity-table-connector` (Scorpio's entities) and `rdf-table-connector`
(the knowledge). A task that fails, as after an outage of the database, is restarted by Strimzi (`autoRestart` on
both KafkaConnectors): at its next reconciliation, within about two minutes, and then after 2, 6, 12 … up to 60 minutes
while it keeps failing.

**What a restart passes on.** Every start of a connector task publishes its whole table, as the validation's refresh. Before that, it passes on what the database changed since the connector's last stored position, in order and with deletions: the snapshot mode `always_from_slot` of the connector image (`kafka.connect.snapshotMode: custom`, `snapshotModeName`). Debezium's own `always` skipped those changes, so an entity deleted while Connect was down stayed in the validation and the history.

**The heartbeat.** That catch-up ends only when the database writes again, so each connector updates one row of the table `debezium_heartbeat` in its database every 5 seconds (`kafka.connect.heartbeatIntervalMs`). The helm hook Job `debezium-heartbeat-tables` of the kafka release creates both tables on every install and upgrade, as the owner of Scorpio's database and as `flink.db.writeUser` in the knowledge's database, and fails the release when it can't. Without the table a connector logs `Could not execute heartbeat action` every 5 s, its snapshot after a restart in a quiet database waits, and the platform watchdog raises `ConnectorState` as critical. The heartbeat records go to `__debezium-heartbeat.iff` and `__debezium-heartbeat.iff.ngsild`, kept for an hour; they reach no bridge and no validation.

**Rollback** to Debezium's `always`: set `kafka.connect.snapshotMode: always`, `snapshotModeName: ""` and `heartbeatIntervalMs: 0`. The release that brings Debezium 3.1.3 (before: 1.8.1) needs no step of its own for the **upgrade**:

- The new connectors read the offsets of the old ones. As after every restart of Kafka Connect, they then publish both
  tables once completely (`snapshot.mode: always`).
- For about a minute both connector tasks are `FAILED`, as the new image starts before Strimzi applies the renamed
  options. The platform watchdog may raise `ConnectorState` for both; the alerts close by themselves.

A **rollback** to 1.8.1 needs a preparation. After a snapshot, 3.1.3 stores `"snapshot": "INITIAL"` in the offset; 1.8.1
expects `true` or `false` there, its task fails with a `ClassCastException`, and no restart helps. The first change of a
table after the snapshot removes the field. Entities change all the time, the knowledge hardly ever does.

Before the rollback, write one row of each table unchanged, after the last restart of Kafka Connect, and wait for more
than a minute, until Connect has stored the offsets:

```bash
PRIMARY=$(kubectl -n iff get pod -l cluster-name=acid-cluster,spilo-role=master -o name)
kubectl -n iff exec $PRIMARY -c postgres -- psql -U postgres -d ngb -c \
  "update public.entity set id=id where id=(select min(id) from public.entity)"
kubectl -n iff exec $PRIMARY -c postgres -- psql -U postgres -d flink -c \
  "update public.rdf set subject=subject where ctid=(select min(ctid) from public.rdf)"
sleep 70
# no "snapshot" in either answer: the rollback is safe
for c in entity rdf; do kubectl -n iff exec kafka-connect-connect-0 -- \
  curl -s localhost:8083/connectors/$c-table-connector/offsets; echo; done
```

An update of an empty table (`UPDATE 0`) changes nothing; then, or when a connector already fails after the rollback,
correct its offset. For `rdf-table-connector`, with `jq` on the machine `kubectl` runs on:

```bash
CONNECT="kubectl -n iff exec kafka-connect-connect-0 -- curl -s -H Content-Type:application/json"
URL=localhost:8083/connectors/rdf-table-connector
$CONNECT -X PUT $URL/stop
$CONNECT $URL/status      # go on when the connector is STOPPED
OFFSETS=$($CONNECT $URL/offsets | jq -c 'del(.offsets[].offset.snapshot_completed) | .offsets[].offset.snapshot = true')
$CONNECT -X PATCH $URL/offsets -d "$OFFSETS"
$CONNECT -X PUT $URL/resume
```

## Keycloak on Upgrade and Rollback

The release that brings Keycloak 26.8 (before: 25.0.0) changes Keycloak's database, so it needs a
backup first. Nobody can sign in or renew a token while Keycloak restarts, usually for some minutes
(with millions of sessions longer: Keycloak migrates about 7,500 session rows per second). Access
tokens live 5 minutes, so components may refuse requests until it is back.

1. List the sign-ins the new limits end, and onboard those devices again or raise the limit
   ([Realm security settings](#realm-security-settings)): `./list-offline-sessions.sh`
2. Dump Keycloak's database, before anything else changes, and note the image that runs now; the
   way back needs both:

   ```bash
   ./keycloak-db.sh dump keycloak-25.dump
   kubectl -n iff get keycloak keycloak -o jsonpath='{.spec.image}'
   ```

   The file holds all password hashes and client secrets. Only you can read it; keep it as safe as
   the platform's Secrets, outside the cluster, and delete it once you have accepted the upgrade.
3. Upgrade Keycloak's operator with `bash install_operators.sh keycloak`. On an offline platform run
   `prepare-airgap.bash` first and set `OFFLINE=true`, or the operator's image comes from quay.io. The
   old server restarts once and goes on.

   Then upgrade the release, with the same environment and `--set` options as at the installation
   (`helm -n iff get values keycloak` shows the registries and `mainVersion`):
   `./helmfile -l app=keycloak apply`. A platform with images of its own needs the new Keycloak image
   in its registry before. The preview lists Secrets as changed, because it cannot see their present
   content; the upgrade keeps them. The Job `keycloak-xana-identity` waits for
   the new server and then adjusts the realm.
   Keycloak is away twice, for about a minute altogether on a small platform. Bridges that need a
   token in that time may restart and recover by themselves.
4. Check: `kubectl -n iff logs job/keycloak-xana-identity --all-containers` ends without `ERROR`, and
   a user signs in.

The operator reads the admin's credentials from the Secret `keycloak-bootstrap-admin`, a copy of
`keycloak-initial-admin`, which stays the one to use. Keycloak uses them only to create the admin of a
new platform.

**What stays:** users, passwords, roles, clients and their secrets, device sign-ins within the limits,
and the address (issuer) in every token. **What changes:**

* Keycloak's admin API accepts only tokens with the client scope `kc-admin-api`. The chart gives it
  to `xana-user-admin`. A client of your own that calls the admin API with its own token needs it
  too: admin console → *Clients* → the client → *Client scopes* → *Add client scope*.
* The Keycloak features `token-exchange` and `admin-fine-grained-authz` are off, as no component uses
  them. If a tool of yours exchanges tokens the old way, add `token-exchange:v1` and
  `admin-fine-grained-authz:v1` to `spec.features.enabled` in `charts/keycloak/templates/keycloak.yaml`.
* Keycloak sets *Full scope allowed* at its own two admin clients, `admin-cli` and
  `security-admin-console`, whose tokens no longer list the roles. This is part of its own migration.
* A password sign-in through the token endpoint with a wrong password is answered with `400`
  instead of `401` (`invalid_grant` in both cases).

**The way back** is the dump. Never let Keycloak 25 run on the upgraded database: it starts, but
writes sessions that Keycloak 26 does not find later. Everything since the dump is lost: new users,
changed passwords and new device sign-ins.

```bash
# stop Keycloak, and wait until its pod is gone
kubectl -n iff patch keycloak keycloak --type merge -p '{"spec":{"instances":0}}'
kubectl -n iff wait --for=delete pod/keycloak-0 --timeout=300s
./keycloak-db.sh restore keycloak-25.dump
# the old operator does not know this field
kubectl -n iff patch keycloak keycloak --type merge -p '{"spec":{"bootstrapAdmin":null}}'
# the old operator; the new resource definitions stay, as Kubernetes refuses the old ones over them
kubectl -n iff apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/25.0.0/kubernetes/kubernetes.yml
kubectl -n iff rollout status deployment/keycloak-operator --timeout=300s
# start the old server, with the image noted in step 2; never the new one on the restored database
kubectl -n iff patch keycloak keycloak --type merge -p '{"spec":{"instances":1,"image":"<image of step 2>"}}'
kubectl -n iff wait --for=jsonpath='{.status.readyReplicas}'=1 statefulset/keycloak --timeout=600s
# then, in a checkout of the release before
./helmfile -l app=keycloak apply
```

## Fuseki Access on Upgrade

Since #1370, Fuseki is reachable in the cluster only as [helm/charts/fuseki/README.md](charts/fuseki/README.md) describes. Port 3030 serves only queries; updates and graph writes go to 3031. A NetworkPolicy admits only the ingress controller, the KMS deployer and the listed readers. Before upgrading a platform, check its in-cluster Fuseki clients:

- **XANA:** its backend in the namespace `xana-pdt` keeps reading on 3030 through the default `fuseki.networkPolicy.readers` entry. If XANA runs in another namespace, or its backend pods have other labels, add a matching entry. Otherwise label the pods `fuseki-access: read`, or XANA's value hints stop working.
- **Any other client that reads** at `fuseki:3030` needs the label or a `readers` entry.
- **Any client that writes** moves to port 3031 and labels its pods `fuseki-access: write`.

Clients through the ingress (`https://<fuseki host>/…`) are unaffected.

**A new pod's first connections.** k3s admits a new pod under a NetworkPolicy a moment after the pod starts. So every in-cluster client's first connections to Fuseki may be refused for about a second after its pod starts. `fuseki_kms.sh` (the KMS deployer) waits up to `FUSEKI_WAIT` seconds (30) for Fuseki to answer. XANA's backend has no retry for its Fuseki calls: a value hint asked for in that first second fails once. This is a known effect for readers, and asking again answers. A client of your own should retry a refused connection briefly.

## Flink Access on Upgrade

Since #1607, Flink's services are reachable only from the platform's own components, as [helm/charts/flink/README.md](charts/flink/README.md) describes. Before upgrading a platform:

- **XANA:** its backend in the namespace `xana-pdt` keeps reading the jobs through the default `flink.networkPolicy.clients` entry. If XANA runs in another namespace, or its backend pods have other labels, add a matching entry.
- **A client of your own** that reads Flink's REST service needs an entry in `flink.networkPolicy.clients`.
- **Flink's web page** opens through `kubectl -n iff port-forward svc/flink-jobmanager-rest 8081`.

## Kafka Access on Upgrade

Since #1651, Kafka's listeners admit only the pods of the platform's namespace and the clients listed in `kafka.networkPolicy.clients`. Strimzi puts them into the NetworkPolicy it generates. Before upgrading a platform:

- **XANA:** its backend in the namespace `xana-pdt` keeps reading the consumer lag through the default `kafka.networkPolicy.clients` entry. If XANA runs in another namespace, or its backend pods have other labels, add a matching entry.
- **A client of your own** in another namespace needs an entry in `kafka.networkPolicy.clients`: a namespace and a pod selector.
- `kubectl port-forward` (and kubefwd, which the tests use) is not subject to the policy.
- `kafka.networkPolicy.enabled: false` turns the restriction off, e.g. on a cluster without NetworkPolicy support. Strimzi's operator setting `generateNetworkPolicy: false` turns off its policies altogether.

## Context Broker Egress on Upgrade

Since #1417 the context broker connects only to the platform services it needs, to the listed notification targets inside the cluster and to addresses outside it ([helm/charts/scorpio/README.md](charts/scorpio/README.md#egress)). Before upgrading a platform:

- **Subscriptions that notify a service of yours inside the cluster over HTTP** stop being delivered unless you list the service in `scorpio.egressPolicy.notificationTargets`. Find them with a token of a user that may read subscriptions, here the endpoints of the first 1000:

  ```bash
  curl -s -H "Authorization: Bearer ${TOKEN}" "http://ngsild.local/ngsi-ld/v1/subscriptions?limit=1000" \
    | jq -r '.[] | "\(.id)\t\(.notification.endpoint.uri | sub("//[^/@]*@"; "//"))"'
  ```

  Endpoints at the platform's MQTT broker, at XANA's backend and outside the cluster keep working. If XANA runs in another namespace than `xana-pdt`, add it to the list.
- **A cluster other than k3s, and every production installation,** sets `podCidr`, `serviceCidr` and `nodeCidrs` in its environment file.

## Sizing

The resources the environments set are for **test and debug** (k3d, CI, a small demo). Every component is a single instance with small limits, so a load test or a real plant soon reaches them. A production installation has to size them for its own load; a production profile with tested sizing is planned (#1411). What the defaults were tested with:

| Component | Default (`environment/default.yaml`, charts) | Seen under load (k3d) |
| --- | --- | --- |
| Kafka | one KRaft node, controller and broker in one pod; requests 200m / 400Mi, limits **500m CPU / 800Mi**, `-Xmx400m`; Strimzi's default probes (liveness: timeout 5 s, period 10 s, 3 failures). `production`: limits 800m / 1000Mi, `-Xmx500m` | At about 50 attribute updates/s and about 1,000 writes/s on the trigger topic, the liveness probe killed the node twice in 10 minutes: the co-located controller couldn't serve its event queue in time and fenced its own broker. 22 % of CPU periods were throttled even when mostly idle. With limits 2 CPU / 2Gi the same load ran without a restart, at up to about 450m CPU and 1 Gi, with 1.8 % throttling (#1241). |
| Flink | one session cluster, **one TaskManager with 3 slots**, 1 CPU, 2500m process memory, RocksDB state | Core Services and the SHACL validation run in the same TaskManager. During a replay of the validation's trigger topic the TaskManager was OOM-killed 10 times, and each kill also restarted Core Services, so no alert was forwarded until it was back (#1246). Throughput with RocksDB is about 70–120 records/s, disk-bound; see [High-throughput profile](#high-throughput-profile) for more. |

What a production installation must raise:
- **Kafka:** the CPU limit well above 500m, measured against the expected write rate with CPU throttling recorded (`container_cpu_cfs_throttled_periods_total`). Raise the heap and the memory limit around it, and the liveness probe's timeout and failure threshold. Consider separate controller and broker nodes, and more than one broker for availability.
- **Flink:** TaskManager memory and slots for the validation's state and the replay of a re-snapshot, or the high-throughput profile's HashMap backend.
- **Core Services and the validation share the TaskManager.** An OOM of the validation job restarts Core Services and stops the alerts. Run Core Services in a Flink deployment of its own (the options are in #1246), or size the shared TaskManager for the validation's worst case, knowing that an OOM still stops both.

# Timing of Alerts

An alert of the SHACL validation goes from the attribute's record in Kafka through the validation job to `iff.alerts.bulk`, from there through Core Services to `iff.alerts`, and the alerta-bridge posts it to Alerta. These values of `values.yaml.gotmpl` decide how long that takes, what is held back and what a restart keeps:

| Value | Default | What it does |
| --- | --- | --- |
| `flink.miniBatchLatencyMilliseconds` | `100` | how long the validation collects changes before it processes them |
| `flink.networkBufferTimeoutMilliseconds` | `0` | how long the validation holds a record at most before it hands it to its next operator; `0`: not at all |
| `alertForwarding.quietMilliseconds` | `500` | Core Services forwards an alert once no record of it came for this long |
| `alertForwarding.maximumWaitMilliseconds` | `10000` | ... and at the latest after this long, with the newest state |
| `alertForwarding.lookBackMilliseconds` | `600000` | how far back Core Services reads when it starts |

Set them in an environment's file (`environment/<name>.yaml`). The first two take effect when the validation is deployed (`make flink-deploy`), the others when the Flink cluster is (`./helmfile -l app=flink apply`).

**Why Core Services waits.** A value that is sent again unchanged reaches the validation's joins as the withdrawal of the old value and the addition of the same one. When a batch ends between the two, the validation writes a wrong verdict and corrects it with a later batch: a correct alert closes for a moment, or a false one is raised. The last record of an alert is the right one. Core Services waits these moments out, so Alerta doesn't see them, and neither does it see an alert that really lasts less than the quiet time.

- **Keep the quiet time at least four times the batch latency.** With less, such moments reach Alerta. Rendering the platform or the validation then prints a warning that names both values.
- **A change of one value reaches `iff.alerts` after 0.55 to 0.8 s** in the median of our measurements, depending on the rule type; single ones take over 1 s.
- **The short times cost CPU.** Against batches of 500 ms and a buffer timeout of 100 ms, the validation took 60 % more CPU with the default profile and 25 % more with `highthroughput`, at 50 values/s. At 400 values/s the default profile used 0.88 of its one core instead of 0.50. It read a backlog 28 % more slowly, `highthroughput` about half as fast.
- **An installation that needs the throughput**, as a guide above 1500 values/s with `highthroughput`, sets 250 ms, a buffer timeout of 100 ms and a quiet time of 1000 ms. Alerts then take 1.3 to 2.7 s.
- **Don't set the buffer timeout to a few milliseconds**: 5 ms took nearly a core even when idle. `0` hands each record on without a timer.
- **Under overload a few wrong moments last longer than the quiet time** and still reach Alerta.
- **An application that reads `iff.alerts.bulk` itself sees every such moment.** See "Reading alerts from Kafka" below.
- `RESYNC_QUIET` of the resync (30 s) has to be longer than the maximum wait; the resync checks it.

When Core Services starts, it reads the last 10 minutes of `iff.alerts.bulk` again (`alertForwarding.lookBackMilliseconds`; the retention of the topic follows the value), so an outage of it up to that long loses no alert. What is written earlier than that, in a longer outage, is lost. Every alert that changed in that time is posted a second time, and **one that was closed by hand in it opens again**. Its log says how many: `Look-back after the start: ... alerts read again, ... of them forwarded`.

## Reading alerts from Kafka

An application can read alerts from two topics. `iff.alerts` holds what Alerta gets, after the wait. `iff.alerts.bulk` is earlier by the quiet time and holds the wrong moments as well. Which of them an application may act on depends on the rule type. This is measured, with identical values sent again and again to machines that satisfy a rule and to machines that violate it:

| A raise in `iff.alerts.bulk` can be acted on at once | Act only on `iff.alerts`: a false raise is possible |
| --- | --- |
| `sh:minInclusive`, `sh:maxInclusive` | `sh:minCount` (a missing value) |
| `sh:maxLength`, `sh:pattern`, `sh:in`, `sh:hasValue` | `sh:xone` |
| `sh:datatype` | `sh:not` |
| `sh:class` | `sh:node` on the object of a relationship |
| `sh:or` and `sh:and` over such checks | SPARQL constraints with `NOT EXISTS` |
| SPARQL constraints that only test a value (`FILTER`) | |

The reason: for a moment the value is missing. A check on a value has nothing to object to then, but a rule that needs the value is violated. For `sh:xone` and `sh:not` it is the same the other way round: without the value, no branch is violated any more.

- **A clear counts only after the quiet time, for every rule type.** The alert of a violation that lasts can be cleared for a moment in `iff.alerts.bulk`. A record without a value is a clear.
- **The severity makes no difference.**
- **The rule type is in the event's name**, for example `MaxInclusiveConstraintComponent(...)` or `CountConstraintComponent(...)`. For a SPARQL constraint the name holds the shape, `SPARQLConstraintComponent(<shape>)`, so a `NOT EXISTS` doesn't show: look at the query.
- **Not covered by the measurement:** rules that aggregate over time, and `sh:or` or `sh:and` with a count or a `sh:not` inside. Take `iff.alerts` for them.

For example, an application that lowers the feed rate above a temperature limit can act on the raise of `MaxInclusiveConstraintComponent(...)` in `iff.alerts.bulk`, and should wait for the clear in `iff.alerts` before it goes back. Neither topic replaces the safety functions of a machine: their delay is measured, not guaranteed.

# High-throughput profile

The SHACL validation job keeps its state in **RocksDB by default**. RocksDB runs stable with little memory, which matters on test systems, but it is disk-bound: about 70-120 attribute records/s on k3d.

The high-throughput profile is **opt-in**. It runs the validation job on the **HashMap** state backend, which keeps the state on the TaskManager's JVM heap, with one slot per TaskManager. It is the helmfile environment `highthroughput`, an overlay on `environment/default.yaml` (`environment/highthroughput.yaml`):

| Value | Default | `highthroughput` |
| --- | --- | --- |
| `flink.stateBackend` | `rocksdb` | `hashmap`: no RocksDB option, no incremental checkpoints |
| `flink.checkpointInterval` | `30 s` (only with `CHECKPOINT=true`) | `60 s`, always: HashMap takes full checkpoints only |
| `flink.validationParallelism` | `flink.defaultParalellism` (1) | `2` |
| `flink.taskmanager.slots` | `3` | `1` |
| `flink.taskmanager.memory` (process size) | `2500m` | `4000m` |
| `flink.taskmanager.cpu` | `1` | `2` |
| `flink.taskmanager.managedMemory` | Flink's share (RocksDB needs it) | `280m` |
| `flink.taskmanager.cpuLimitFactor` | `1.0` | `1.0` |

The validation statementset picks its backend when the shacl chart is rendered (`flink.stateBackend` in `values.yaml.gotmpl`), so the same `make helm` build serves both profiles; no separate generator build is needed. Flink starts the TaskManagers on demand, one per slot that a job needs: with the profile that is one for the core services plus `validationParallelism` for the validation.

Measured on k3d with step-1 settings and one model:

| Setup | Throughput |
| --- | --- |
| RocksDB (default) | ~70-120 records/s, disk-bound |
| HashMap, one TaskManager with 3 slots, 2 CPU | ~830 records/s |
| HashMap, 1 slot per TaskManager (2 CPU / 4000m, 280m managed), parallelism 2 | keeps up with ≥1600 records/s |
| HashMap, the same, parallelism 4 | keeps up with ≥4000 records/s |

With RocksDB, 2 slots on one TaskManager stalled, because the 4 mb write-buffer budget comes from each slot's managed memory.

## Deploying the profile

Deploy the platform **and** the validation with the same environment. `HELMFILE_ENVIRONMENT` is read by every helmfile call, including the ones that `install-platform.sh` and `make flink-deploy` run. `install-platform.sh -e highthroughput` sets it for the installation; `make flink-deploy` runs in a shell of its own, so export it there as well:

```
export HELMFILE_ENVIRONMENT=highthroughput
(cd ../test && bash ./install-platform.sh -e highthroughput -c all)
(cd ../semantic-model/shacl2flink && make flink-deploy)
```

To switch an installed platform, undeploy the validation, apply the Flink cluster, and deploy the validation again, all with the variable set:

```
export HELMFILE_ENVIRONMENT=highthroughput
(cd ../semantic-model/shacl2flink && make flink-undeploy)
./helmfile -l app=flink apply
bash ../test/wait-for-flink-jobs.sh 600
(cd ../semantic-model/shacl2flink && make flink-deploy)
```

The validation's fingerprint includes the rendered backend, so `make flink-deploy` replaces a validation that was deployed with the other profile. A validation rendered without the variable on a profile cluster would run RocksDB with only 280m managed memory per TaskManager, too little for its write buffers.

For a site other than `default`, add an environment to both `helmfile.yaml` and `helmfile-shacl.yaml` that lists the site's file and then `environment/highthroughput.yaml`, as `highthroughput` does. Raise `flink.validationParallelism` for more throughput, for example 4 (≥4000 records/s measured). Each parallel instance gets a TaskManager of its own, so plan for `validationParallelism + 1` TaskManagers. Above 4, `pipeline.max-parallelism` rises with it, which changes the key groups of the job's state.

## Sizing the TaskManager heap

The HashMap state lives on the task heap. **Rule: task heap ≈ 6-7 × the size of a HashMap checkpoint, plus a GC reserve.** For example, the heap after GC was about 0.9 GB for a 122 MB checkpoint. The checkpoint size is shown in the Flink UI, or by `/jobs/<job id>/checkpoints` (`latest.completed.state_size`).

The task heap is roughly the process size minus 256m metaspace, 10 % JVM overhead (at least 192m), 10 % network memory (at least 64m), 256m framework heap and off-heap, and the managed memory. With 4000m and 280m managed, that is about 2.4 GB, which is enough for checkpoints up to about 300 MB. If the checkpoints grow beyond that, raise `flink.taskmanager.memory` or the parallelism: the state is spread over the parallel instances by key.

## When not to use it

- **Rules that aggregate over the attribute history with a long horizon** (SUM, MIN, COUNT and so on over the versions of an attribute, rather than over its live value, and with `SPARQL_ENGINE=ladder` every SPARQL query with an aggregate, which runs on the ladder over the history). Their state is bounded on **both** backends: each attribute instance keeps only the versions within its time horizon (`ifa:horizon`, default `flink.aggregateHorizon`: `PT24H`), at most the newest `flink.aggregateVersions` of them (the cap). The bound still grows with the number of attribute instances, the horizon and the cap, so many fast-changing attributes with a long horizon or a raised cap need heap accordingly. Watch the checkpoint size. See "The time horizon of aggregates" in [semantic-model/shacl2flink/README.md](../semantic-model/shacl2flink/README.md#the-time-horizon-of-aggregates).
- **Heavy entity-id churn.** The state keeps one deduplication row per key ever seen, and there is no state TTL, so every entity id that comes and goes adds about 2 KB of heap for good. Many short-lived ids (generated per batch, per run, and so on) add up.
- **Memory-tight systems**, such as small test clusters. This is why RocksDB stays the default.

## The K8s e2e shard

The `flink-throughput` shard of K8s e2e (`.github/workflows/k8s-e2e.yaml`) installs the platform with `install-platform.sh -e highthroughput-ci` and runs the shacl2flink target with `HELMFILE_ENVIRONMENT=highthroughput-ci`. That environment is the profile sized for a GitHub-hosted runner (4 vCPU, 16 GB): `environment/highthroughput-ci.yaml` sets 3 TaskManagers × 1792m, 128m managed memory, and a 0.5 CPU request with a limit of 2 CPU. The shard then runs `make test-flink-throughput-e2e` in `semantic-model/shacl2flink`, which:

1. checks that the job runs as the profile says;
2. runs `test-shacl-flink-scorpio-e2e`, whose results must be those of the default profile;
3. injects 400 attribute records/s for 2 minutes into `iff.ngsild.attributes` and requires the job to catch up within 3 minutes.

The shard runs for changes to the profile, to the Flink chart and to its own test, and with the label `e2e-all`.

# Alerts About the Platform Itself

The platform watchdog runs every 2 minutes and posts to Alerta, with the origin `platform-watchdog`. An alert closes by itself once its cause is gone. These name states in which the pods, and mostly the jobs too, look healthy:

| Alert | Meaning | What to do |
|---|---|---|
| `RestartLoop` on `shacl-validation` or `core-services-job` | The Flink job failed and restarted again and again: at least `watchdog.restartLoop.failovers` (3) times within `watchdog.restartLoop.window` (10 minutes). Between two restarts Flink reports it as `RUNNING`, but it does no useful work. | The alert names the newest cause; the JobManager's log has the whole stack trace. Fix the cause and deploy the job again. A refresh or a resync doesn't help, and Kafka Connect isn't restarted for this job meanwhile. |
| `SourceProgress` on `shacl-validation` or `core-services-job` | The Flink job is `RUNNING`, but a Kafka source stayed at its position for longer than `watchdog.sourceStallSpan` (10 minutes) while records wait. Alerts that depend on these records are frozen. | Restart the job; for the validation `make shacl-resync REPLACE=fresh` in `semantic-model/shacl2flink`. |
| `SourcesUnknown` on the same | What the sources read can't be assessed: Flink or Kafka didn't answer. A `SourceProgress` alert stays as it was. | Check what the alert names. |
| `CoreServicesState` on `core-services-job` | Core Services is missing, or hasn't been running for more than 5 minutes. No alert of the validation is raised or closed meanwhile. A resync, which restarts it on purpose, isn't reported. | Deploy the `sql-core` release again (`helmfile apply`). |
| `BridgeHealth` on `mqtt-bridge` with the value `no Kafka producer` | The MQTT bridge can't connect to Kafka, so values from devices don't arrive. Its pod stays ready, as EMQX authenticates MQTT clients through it. | Check the Kafka brokers. The bridge keeps trying to connect. |

`RestartLoop` closes when the job has run for a whole window without a failover, or when it was stopped or removed on purpose. A job that fails less often, e.g. every 15 minutes, isn't found with the defaults: set a longer window for that.

`SourceProgress` can't see everything: a job that has read nothing since its start looks the same to Flink whether records wait for it or not. The watchdog then counts only records that came after it first saw the job so.

# Troubleshooting

1. Keycloak instance not ready or there is no 'iff' realm. Check the keycloak realm import job, it can timeout if the postgres database does not come up on time. You can delete the job and the keycloak operator will automatically create a new one. Afterwards keycloak should come up.
2. Alerta not coming up
   * Error msg in the logs: `alerta.exceptions.ApiError: Could not get OpenID configuration from well known URL: HTTPConnectionPool(host='keycloak.local', port=80): Max retries exceeded with url: /auth/realms/iff/.well-known/openid-configuration`
     * `keycloak.local` url cannot be resolved from within kubernetes, make sure that it is known by the kubernetes dns. For K3s please see #configure-keycloak.local-dns
3. Alerta and/or Scorpio do not resolve keycloak.local

# S3 Backups and (Database) Recovery

By default, the database backups once per day to the internal SeaweedFS S3 storage. It can be configured to backup to another S3 by configuring the s3 object in the `environment/default.yaml` or `environment/production.yaml` profiles like so:

```
s3:
   protocol: 'https' # or 'http'
   endpoint: <S3 Endpoint>
   userAccessKey: <access key>
   userSecretKey: <secret key>
```

The selection of the environment files is dependent to the selected helmfile profile, if no profile is set, the `environment/default.yaml` file is used. In addition, when external S3 storage is used, the built-in object store should be disabled in the profile, create the buckets in external S3 and then update the S3 bucket names in the following sections:

```
objectStore:
   enabled: false
```

```
velero:
  backupBucket: <External S3 bucket name for Velero>
```

```
flink:
  bucket: <External S3 bucket name for Flink>
```

```
db:
  backupBucket: <External S3 bucket name for Postgres>
```

Some Kubernetes Resources which are not easy recoverable are backed up once per day by `velero`.

In case of a database corruption, the database can be recovered from S3 with the following steps:
1. Remove postgres chart: `helmfile -l app=postgres destroy`
2. Switch on database cloning mode in the profile:

   ```
   db:
   ...
      cloneEnabled: true
   ```

3. Clone the database: `helmfile -l app=postgres apply # --set "mainRepo=k3d-iff.localhost:12345" in case you pull images from local`
4. Wait until the postgres pods are up and running
5. Update all other charts: `helmfile apply # --set "mainRepo=k3d-iff.localhost:12345" --set "mainVersion=0.1" in case you pull images from local, adapt accordingly if you are pulling from dockerhub`
6. Recover missing secrets with `velero` by first [installing](https://velero.io/docs/v1.8/basic-install/) it.
7. Listing the `velero` backups and selecting the most recent one:
   
   ```
   velero backup get
   ```
8. Restore backup:
   ```
   velero restore create --from-backup <backup-name> --existing-resource-policy update
   ```
9. Update all charts again `helmfile apply # --set "mainRepo=k3d-iff.localhost:12345" --set "mainVersion=0.1" in case you pull images from local, adapt accordingly if you are pulling from dockerhub`

After that procedure, the database is running and all dependent pods should have been restarted and working with the new password credentials



