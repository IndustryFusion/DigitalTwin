# contracts/platform-identity Specification

## Purpose
Defines the identity the platform's Keycloak realm provides to other components: the
roles operators are given and that components check, who holds which role from the
start (the tenant admin and the default users), and the Keycloak clients the platform
provides to XANA-AI-PDT, with their rights, the contents of their tokens and the
Secrets that carry their credentials, on a new realm and on one that exists already.

## Requirements

### Requirement: The roles operators are given exist by default

The platform's realm SHALL contain, without any manual step, the client roles
`Factory-Admin` and `Factory-Reader` on the broker's client (`scorpio`) and on the
Fuseki client (`fuseki`), the client role `Subscriber` on `scorpio`, the realm role
`kms-admin` and the realm role `Tenant-Admin`.
This SHALL hold for a realm the chart creates and for a realm that existed before the
chart was upgraded. A role that exists SHALL be left as it is.

#### Scenario: A new platform has every role

- **WHEN** the platform is installed and its realm is created
- **THEN** the realm has the client roles `Factory-Admin` and `Factory-Reader` on `scorpio` and on `fuseki`, the client role `Subscriber` on `scorpio`, and the realm roles `kms-admin` and `Tenant-Admin`

#### Scenario: An upgraded platform gets the missing roles

- **WHEN** the Keycloak chart is upgraded on a platform whose realm has no `kms-admin` and no `Tenant-Admin`
- **THEN** after the upgrade the realm has both realm roles, and its existing roles, their descriptions and their holders are unchanged

#### Scenario: An upgraded platform gets the Subscriber role

- **WHEN** the Keycloak chart is upgraded on a platform whose `scorpio` client has no role `Subscriber`
- **THEN** after the upgrade `scorpio` has the client role `Subscriber`, and its other roles and their holders are unchanged

#### Scenario: A role that exists is not changed

- **WHEN** the chart is upgraded on a realm in which `kms-admin` exists with a description set by hand
- **THEN** the role keeps that description and its holders

### Requirement: Each role's meaning

The roles SHALL mean to every component that checks them: `Factory-Admin` on `scorpio`
may read and change the factory's data in the broker; `Factory-Reader` on `scorpio` may
read it; on `fuseki` the factory roles give the same rights; `kms-admin` may deploy and
undeploy KMS packages; `Tenant-Admin` may manage the realm's users in XANA, and no
component SHALL give a token a data right because it carries `Tenant-Admin`.
`helm/README.md` SHALL state this table.

#### Scenario: Tenant-Admin alone reads no data

- **WHEN** a user who holds only `Tenant-Admin` asks the broker for an entity with a token of the `scorpio` client
- **THEN** the broker refuses the request as it refuses a user without roles

#### Scenario: The documentation names every role

- **WHEN** an operator reads the platform's Keycloak section of `helm/README.md`
- **THEN** it lists `Factory-Admin`, `Factory-Reader`, `Subscriber`, `kms-admin` and `Tenant-Admin`, with where each lives and what it allows, and for `Tenant-Admin` that its holder may create users with the data roles through XANA

### Requirement: Subscriber manages subscriptions, not data

`Subscriber` on `scorpio` SHALL mean, to every component that checks it, that its
holder may create, update and delete the broker's subscriptions; it SHALL give no right
to change entities, and it SHALL NOT be implied by `Factory-Reader`, so that a user with
only `Factory-Reader` cannot subscribe. `helm/README.md` SHALL state it in the roles
table. The broker's side of this rule is `contracts/context-broker`'s *Subscriber
manages subscriptions*.

#### Scenario: Factory-Reader alone does not subscribe

- **WHEN** a user who holds only `scorpio`'s `Factory-Reader` creates a subscription in the broker
- **THEN** the broker refuses it with `403`

### Requirement: The tenant admin is the first superuser

The realm SHALL contain, unless the value `keycloak.tenantAdmin.enabled` is `false`
(default `true`), a user `tenant-admin` who holds the realm role `Tenant-Admin` and no
data role: neither `Factory-Admin`, `Factory-Reader` nor `Subscriber` on `scorpio` or
`fuseki`, nor `kms-admin`. On a new realm the realm import SHALL create it.

#### Scenario: A new platform has the tenant admin

- **WHEN** the platform is installed with the default values
- **THEN** the realm has the user `tenant-admin`, its realm roles contain `Tenant-Admin`, and it holds no role of `scorpio` or `fuseki` and not `kms-admin`

#### Scenario: The tenant admin turned off

- **WHEN** the platform is rendered with `keycloak.tenantAdmin.enabled` set to `false`
- **THEN** neither the realm import nor the upgrade Job creates `tenant-admin`, and there is no Secret `credential-iff-tenant-admin`

### Requirement: The tenant admin's password is a one-time password

The password of `tenant-admin` SHALL be generated once and kept across upgrades in the
Secret `credential-iff-tenant-admin` (keys `username` and `password`), and SHALL be
temporary: the user SHALL have the required action `UPDATE_PASSWORD`, so that Keycloak
asks for an own password at the first sign-in. The user SHALL have a first and last
name and a verified e-mail address, so that Keycloak asks for nothing else.

#### Scenario: The Secret holds the one-time password

- **WHEN** the platform is installed with the default values
- **THEN** the Secret `credential-iff-tenant-admin` holds the username and password of `tenant-admin`, and the user has the required action `UPDATE_PASSWORD`

#### Scenario: The first sign-in asks for a new password

- **WHEN** a user with a temporary password and `Tenant-Admin`, as `tenant-admin` is, signs in through `xana-operator`'s login page
- **THEN** Keycloak asks for a new password, and after it is set the sign-in completes with a token that carries `Tenant-Admin`

#### Scenario: The one-time password gives no token by itself

- **WHEN** a password grant on `scorpio` is attempted for `tenant-admin` with the password from its Secret before an own password was set
- **THEN** Keycloak refuses it, since the account is not fully set up

### Requirement: The tenant admin's one-time password is withdrawn once used

While `tenant-admin` has the required action `UPDATE_PASSWORD`, every upgrade SHALL log
a warning that whoever can read `credential-iff-tenant-admin` can claim the superuser.
Once `tenant-admin` exists without `UPDATE_PASSWORD`, the upgrade SHALL empty the
Secret's `password`, add the key `status` saying the one-time password was used, and log
it; later upgrades SHALL keep the Secret as it is. An empty password SHALL never create
`tenant-admin`, neither in the realm import nor in the upgrade.

#### Scenario: The upgrade warns while the one-time password is unused

- **WHEN** the chart is upgraded and `tenant-admin` still has `UPDATE_PASSWORD`
- **THEN** the upgrade Job's log has a line starting with `WARNING user tenant-admin: one-time password not used yet`, and the Secret still holds the password

#### Scenario: The upgrade removes a used one-time password

- **WHEN** `tenant-admin` has signed in and set an own password, and the chart is upgraded
- **THEN** afterwards the Secret `credential-iff-tenant-admin` has an empty `password` and a `status` that says the one-time password was used, the user's own password still works, and the Job's log says the password was removed

#### Scenario: The removed password stays removed

- **WHEN** the chart is upgraded again after the password was removed
- **THEN** the Secret's `password` is still empty and its `status` unchanged

#### Scenario: An empty password creates no tenant admin

- **WHEN** `tenant-admin` was deleted and its Secret has an empty password, and the chart is upgraded
- **THEN** no user `tenant-admin` is created, and the Job's log says so and how to get a new one-time password

### Requirement: Only the upgrade Job changes the tenant admin's Secret

Only the upgrade Job SHALL change `credential-iff-tenant-admin`, through a Kubernetes
token that may read and patch that one Secret and nothing else, held by a container
without Keycloak credentials; the container with the Keycloak credentials SHALL have no
Kubernetes token.

#### Scenario: The Job's Kubernetes token reaches one Secret

- **WHEN** the chart is rendered with the default values
- **THEN** the Job's pod has `automountServiceAccountToken: false`, only its container `tenant-admin-secret` mounts a service-account token, that container has no Keycloak credential in its environment, and the Job's Role allows only `get` and `patch` on the Secret `credential-iff-tenant-admin`

### Requirement: An upgraded realm gets the tenant admin without changing it

On an existing realm the upgrade SHALL create `tenant-admin`, with the password of its
Secret, if no user of that name exists, and SHALL give an existing `tenant-admin`
`Tenant-Admin` if it lacks it. It SHALL NOT change the password, the required actions or
the other roles of a `tenant-admin` that exists.

#### Scenario: An upgraded platform gets the tenant admin

- **WHEN** the chart is upgraded on a platform without a user `tenant-admin`
- **THEN** afterwards `tenant-admin` exists with `Tenant-Admin`, the required action `UPDATE_PASSWORD` and the password of its Secret

#### Scenario: An upgrade keeps the tenant admin's own password

- **WHEN** `tenant-admin` has set an own password, and the chart is upgraded
- **THEN** the own password still works, and the user has no required action

### Requirement: realm_user is not the superuser of a new realm

The installer's user `realm_user` SHALL NOT hold `Tenant-Admin` on a new realm. On an
existing realm the upgrade SHALL neither give `realm_user` `Tenant-Admin` nor take it
away. Its other roles SHALL be unchanged.

#### Scenario: realm_user is no superuser on a new platform

- **WHEN** the platform is installed
- **THEN** a token of `realm_user` for the `scorpio` client does not carry `Tenant-Admin`, and carries its `Factory-Admin`

#### Scenario: An upgrade leaves realm_user's Tenant-Admin as it is

- **WHEN** the chart is upgraded on a platform whose `realm_user` holds `Tenant-Admin`, and again on one whose `realm_user` does not
- **THEN** the first `realm_user` still holds `Tenant-Admin` afterwards, and the second still does not

### Requirement: A default user for each operator role

The realm SHALL contain, when the value `keycloak.defaultUsers.enabled` is `true`
(default `false`; `true` in the local environment, `helm/environment/default.yaml`),
these users, created by the realm import on a new realm:

| User | Roles |
|---|---|
| `factory-admin` | `Factory-Admin` on `scorpio` and on `fuseki` |
| `factory-reader` | `Factory-Reader` on `scorpio` and on `fuseki` |
| `kms-deployer-user` | the realm role `kms-admin` |

#### Scenario: Each default user signs in with the password of its Secret

- **WHEN** each default user's token is fetched with a password grant on `scorpio` and the username and password of its Secret
- **THEN** Keycloak issues it, and the token of `factory-admin` carries `Factory-Admin` among its `scorpio` and `fuseki` roles, that of `factory-reader` `Factory-Reader` among both and not `Factory-Admin`, and that of `kms-deployer-user` the realm role `kms-admin` and no `scorpio` role

#### Scenario: The default users turned off

- **WHEN** the platform is rendered with `keycloak.defaultUsers.enabled` set to `false`
- **THEN** neither the realm import nor the upgrade Job creates the default users, and there are no Secrets for them

#### Scenario: Only the local environment has default users

- **WHEN** the platform is rendered for the local environment, and for an environment that does not set `keycloak.defaultUsers.enabled`
- **THEN** the first has the default users and their Secrets, the second has neither

### Requirement: The default users' passwords are in Secrets

Each default user's password SHALL be permanent, generated once and kept across upgrades
in its own Secret `credential-iff-<username>` with the keys `username` and `password`.
Each default user SHALL have a first and last name and a verified e-mail address and no
required action, so that Keycloak asks for nothing at the sign-in.

#### Scenario: A default user's password survives an upgrade

- **WHEN** the chart is upgraded
- **THEN** each Secret `credential-iff-<username>` holds the same password as before, and the user signs in with it

### Requirement: An upgraded realm gets the default users without changing them

On an existing realm the upgrade SHALL create each default user that is missing, with
the password of its Secret, and SHALL give an existing one the roles of the table it
lacks. It SHALL NOT change an existing user's password, remove a role from it or change
its other settings.

#### Scenario: An upgraded platform gets the default users

- **WHEN** the chart is upgraded on a platform without the default users
- **THEN** afterwards each exists with its roles and signs in with the password of its Secret

#### Scenario: An upgrade changes no password and removes no role

- **WHEN** an administrator changed the password of `factory-reader` and gave it another role, and the chart is upgraded
- **THEN** the changed password still works and the user keeps every role it held

#### Scenario: An upgrade adds a missing role

- **WHEN** `factory-admin` exists without `fuseki`'s `Factory-Admin`, and the chart is upgraded
- **THEN** it holds `Factory-Admin` on `scorpio` and on `fuseki` afterwards

### Requirement: The upgrade says whether a default user's Secret applies

The upgrade SHALL log one line for each default user and for `tenant-admin`: for a user
it creates, that it was added with the password of its Secret
`credential-iff-<username>`; for a user that exists, that its password was not changed
and that the password in its Secret may not apply to it. The log SHALL be readable after
a successful upgrade, until the next upgrade.

#### Scenario: The upgrade's log names a user it adds

- **WHEN** the chart is upgraded on a platform without the user `factory-reader`
- **THEN** the upgrade Job's log has the line `user factory-reader: added with the password of Secret credential-iff-factory-reader`

#### Scenario: The upgrade's log warns that a Secret may not apply

- **WHEN** `factory-reader` exists, an administrator changed its password, and the chart is upgraded
- **THEN** the upgrade Job's log has the line `user factory-reader: exists, password not changed; the password in Secret credential-iff-factory-reader may not apply to it`, and the changed password still works

### Requirement: XANA's client for automatic runs reads and subscribes to live data

The realm SHALL contain a confidential client `xana` with a service account and no
browser or password sign-in. Its service account SHALL hold `scorpio`'s
`Factory-Reader` and `Subscriber` directly, so that its tokens may read the factory's
data and manage the broker's subscriptions for XANA's live updates and machine events
whatever its client scopes map, and SHALL hold no role that changes entities or users,
in particular not `Factory-Admin`.

#### Scenario: The xana token carries its two roles

- **WHEN** a token is fetched with the client credentials from `keycloak-client-secret-xana`
- **THEN** it carries `Factory-Reader` and `Subscriber` among its `scorpio` roles, and not `Factory-Admin`

#### Scenario: The xana client reads an entity

- **WHEN** a token is fetched with the client credentials from `keycloak-client-secret-xana` and an entity is read from the broker with it
- **THEN** the broker answers with the entity

#### Scenario: The xana client creates and deletes a subscription

- **WHEN** the same token creates a subscription to an entity type in the broker and then deletes it
- **THEN** the broker accepts both, with `201` and `204`

#### Scenario: The xana client cannot change data

- **WHEN** the same token is used to change an attribute in the broker
- **THEN** the broker refuses the change with `403`

#### Scenario: The xana client cannot sign in users

- **WHEN** a password grant is attempted for the `xana` client
- **THEN** Keycloak refuses it

### Requirement: XANA's client is accepted by the platform's MQTT broker

The access tokens of `xana` SHALL carry `mqtt-broker` in their audience, as those of
`scorpio` do, so that the MQTT bridge, which accepts only tokens for that audience,
lets XANA connect to the MQTT broker for its live updates. This SHALL hold on a new
realm and, after the chart's upgrade, for an existing `xana`. It SHALL give `xana` no
right beyond the bridge's for `Factory-Reader`: subscribing to its realm's SparkplugB
topics, not publishing there.

#### Scenario: The xana token is for the MQTT broker

- **WHEN** a token is fetched with the client credentials from `keycloak-client-secret-xana`
- **THEN** its `aud` claim contains `mqtt-broker`

#### Scenario: The MQTT broker accepts a xana token

- **WHEN** a client connects to the platform's MQTT broker with the username `xana-explorer` and that token as its password, and subscribes to a SparkplugB topic of the realm (`spBv1.0/<realm>/DDATA/<gateway>/<device>`), and the broker's admin then publishes a message on that topic
- **THEN** the connection and the subscription are accepted, and the subscriber receives the message

#### Scenario: The xana token publishes no device data

- **WHEN** a client connected with a `xana` token publishes on a SparkplugB topic of the realm
- **THEN** the broker drops the message, and a subscriber of that topic receives nothing

#### Scenario: An upgraded xana gets the audience

- **WHEN** the chart is upgraded on a platform whose client `xana` exists without the audience of `mqtt-broker`
- **THEN** afterwards a `xana` token's `aud` contains `mqtt-broker`, and the client's other settings, its secret and its service account's roles are unchanged

### Requirement: XANA's client for operators signs in with authorization code and PKCE

The realm SHALL contain a confidential client for XANA's operators, named by the value
`keycloak.xanaOperator.client` (default `xana-operator`), through which XANA signs
operators in at Keycloak's login page with the authorization code flow. It SHALL have
the standard flow on, the password grant, the implicit flow and the service account
off, and SHALL require PKCE with the method `S256`.

#### Scenario: An operator signs in with code and PKCE

- **WHEN** an authorization request for the client carries a `S256` code challenge and a configured redirect URI, the user signs in on the login page, and the code is exchanged with the code verifier and the secret of `keycloak-client-secret-xana-operator`
- **THEN** Keycloak redirects to that redirect URI with a code, and the exchange returns an access token and a refresh token

#### Scenario: A code exchange without the verifier is refused

- **WHEN** a code of such a request is exchanged with the client's secret but without the code verifier
- **THEN** Keycloak refuses the exchange

#### Scenario: An authorization request without PKCE is refused

- **WHEN** an authorization request for the client carries no code challenge
- **THEN** Keycloak issues no code

#### Scenario: No password grant on the operator client

- **WHEN** a password grant is attempted for the client with its secret and a user's valid password
- **THEN** Keycloak refuses it

### Requirement: The operator client redirects only to configured URIs

The operator client's redirect URIs SHALL be exactly the value
`keycloak.xanaOperator.redirectUris` and its post-logout redirect URIs exactly
`keycloak.xanaOperator.postLogoutRedirectUris`, without wildcards. In the local
environment they SHALL default to `http://xana.local/api/auth/callback` and
`http://xana.local/`; elsewhere they SHALL be empty until an installation sets them,
and the client SHALL exist all the same.

#### Scenario: Another redirect URI is refused

- **WHEN** an authorization request for the client names a redirect URI that is not configured
- **THEN** Keycloak refuses it and redirects nowhere

Rendering the platform SHALL fail, naming the value, when a redirect or post-logout
redirect URI is not absolute, contains `*` or a fragment, or uses another scheme than
`https` while `keycloak.xanaOperator.allowHttpRedirectUris` is not `true` (it is `true`
only in the local environment), or when a post-logout redirect URI is `+`. It SHALL also
fail, naming the value, for a URI not of the strict form `<scheme>://<host>[:<port>][<path>]`:
the scheme `https` (or `http` as above), a host of letters, digits, `.` and `-`, a port of
digits, and a path of `/`, RFC 3986's unreserved characters (letters, digits, `-`, `.`,
`_`, `~`) and percent-encodings only, without a query; and for a login theme
(`keycloak.xanaOperator.loginTheme`) that is not empty or of lower-case letters, digits
and `-`. The client's `webOrigins` SHALL be empty, in the realm import and after every
upgrade.

#### Scenario: The local environment's URIs

- **WHEN** the platform is rendered for the local environment
- **THEN** the client's redirect URIs are `http://xana.local/api/auth/callback` and its post-logout redirect URIs `http://xana.local/`

#### Scenario: A wildcard URI fails the rendering

- **WHEN** the platform is rendered with a redirect URI `https://xana.example.com/*` or a post-logout redirect URI `+`
- **THEN** the rendering fails with a message that names the value

#### Scenario: A URI with a quote, blank or shell character fails the rendering

- **WHEN** the platform is rendered with a redirect or post-logout redirect URI that holds a quote, a blank, a newline, `;`, `&`, `|`, `$`, a backtick, `\`, `<`, `>`, a parenthesis or brace, or a query (`?`)
- **THEN** the rendering fails with a message that names the value

#### Scenario: A login theme that is not a theme's name fails the rendering

- **WHEN** the platform is rendered with `keycloak.xanaOperator.loginTheme` `xana' -s x='y`
- **THEN** the rendering fails with a message that names `keycloak.xanaOperator.loginTheme`

#### Scenario: A plain http URI fails outside the local environment

- **WHEN** the platform is rendered for an environment without `keycloak.xanaOperator.allowHttpRedirectUris` and with the redirect URI `http://xana.example.com/api/auth/callback`
- **THEN** the rendering fails with a message that names the value

#### Scenario: No web origin

- **WHEN** the operator client exists with a web origin set by hand, and the chart is upgraded
- **THEN** afterwards its `webOrigins` is empty

### Requirement: XANA signs operators in safely

XANA's backend SHALL send with each authorization request of the operator client a
fresh, unguessable `state` bound to the browser's session, a fresh `nonce` and the
`S256` challenge of a fresh PKCE verifier. It SHALL refuse a callback whose `state` is
missing or differs, before exchanging the code, and an ID token whose `nonce` differs,
and SHALL exchange the code only from its backend. Keycloak enforces only PKCE.

#### Scenario: XANA refuses a callback with a foreign state

- **WHEN** XANA's callback receives a code with a `state` it did not issue for that browser session
- **THEN** XANA does not exchange the code and signs nobody in

#### Scenario: XANA refuses an ID token with another nonce

- **WHEN** the ID token of an exchange carries a `nonce` other than the one XANA sent
- **THEN** XANA signs nobody in

### Requirement: The operator client's credentials are in a Secret

The id and secret of the operator client SHALL be in the Secret
`keycloak-client-secret-xana-operator` in the platform's namespace, with the keys
`CLIENT_ID` and `CLIENT_SECRET`, and the Secret SHALL keep its secret across upgrades.

#### Scenario: The operator client's secret survives an upgrade

- **WHEN** the chart is upgraded
- **THEN** `keycloak-client-secret-xana-operator` holds the same `CLIENT_SECRET` as before, and a code exchange with it succeeds

### Requirement: Operator tokens carry what XANA and the platform need

An access token of the operator client SHALL carry, for the signed-in user, the claims
read from an operator's token today: the user's `Factory-Admin`, `Factory-Reader` and
`Subscriber` on `scorpio` and `Factory-Admin` and `Factory-Reader` on `fuseki`, the realm
roles `Tenant-Admin` and `kms-admin`, the audience `mqtt-broker`, the PostgREST claim
`role`, the IFRIC claims where the platform sets them, and the user's name and e-mail.
It SHALL carry no other role of the user.

#### Scenario: An operator's token carries the operator's roles

- **WHEN** `factory-admin` signs in through the operator client
- **THEN** the access token carries `Factory-Admin` among its `scorpio` and `fuseki` roles, `mqtt-broker` in its `aud`, the claim `role`, and the user's `preferred_username` and e-mail, and neither `offline_access` nor a role of `realm-management`

#### Scenario: The broker accepts an operator's token

- **WHEN** `factory-reader` signs in through the operator client and reads an entity from the broker with the access token
- **THEN** the broker answers with the entity

### Requirement: Operator tokens name the user by id

An access token of the operator client SHALL carry the user's id as `sub`, through a mapper
of the client itself: Keycloak 25 adds `sub` only through its client scope `basic`, which a
realm imported before Keycloak 25 lacks.

#### Scenario: An operator's token names the user by id

- **WHEN** a user signs in through the operator client on a realm without the client scope `basic`
- **THEN** the access token's `sub` is the user's id in the realm

#### Scenario: The upgrade adds the id to operator tokens

- **WHEN** the chart is upgraded on a platform whose operator client has no mapper `sub`
- **THEN** afterwards an operator's access token carries `sub`, the user's id

### Requirement: Operator sessions are never offline

The operator client SHALL have the client scope `offline_access` neither as a default
nor as an optional scope, and its tokens SHALL NOT carry the realm role
`offline_access`, so that its refresh tokens are never offline tokens and the realm's
session limits end an operator's session.

#### Scenario: The refresh token is not an offline token

- **WHEN** a user signs in through the operator client, also when the authorization request asks for the scope `offline_access`
- **THEN** no refresh token Keycloak issues for it is an offline token (`typ` `Refresh`, not `Offline`)

### Requirement: An existing realm gets the operator client with its security settings

On an existing realm the upgrade SHALL create the operator client if it is missing, with
the secret from its Secret, and SHALL set on every upgrade, also over a change by hand,
its security settings to the configured values: its flows, PKCE `S256`, its redirect
URIs, the roles its tokens may carry and no `offline_access` scope. It SHALL NOT change
the secret of an existing operator client.

#### Scenario: Upgrading a platform without the operator client

- **WHEN** the chart is upgraded on a platform whose realm has no operator client
- **THEN** afterwards the client exists with the settings above, and an operator signs in through it with code and PKCE

#### Scenario: Upgrading resets a weakened operator client

- **WHEN** the operator client exists with the password grant on, PKCE off, a wildcard redirect URI and `offline_access` among its default scopes, and the chart is upgraded
- **THEN** afterwards the password grant is off, PKCE `S256` is required, the redirect URIs are the configured ones, `webOrigins` is empty, `offline_access` is neither a default nor an optional scope, and the client's secret is unchanged

### Requirement: The upgrade sets the operator client's role scope and mappers exactly

On every upgrade the operator client's scope mappings SHALL become exactly the roles its
tokens may carry, and its protocol mappers exactly the configured ones, each with its
configured type and config. The upgrade SHALL remove every other scope mapping and
mapper, also one added by hand, and log each.

#### Scenario: Upgrading resets the operator client's role scope and mappers

- **WHEN** the operator client has the realm role `offline_access` and `scorpio`'s `Factory-Writer` among its scope mappings, a mapper added by hand, and its mapper `sub` changed to put the id into no access token, and the chart is upgraded
- **THEN** afterwards its scope mappings are exactly the configured ones, the mapper added by hand is gone, the mapper `sub` has its configured config again, and the upgrade Job's log names each removed scope mapping and mapper

### Requirement: The operator client's sign-in pages look like XANA

The operator client SHALL have the client attribute `login_theme` set to the value
`keycloak.xanaOperator.loginTheme` (default `xana`, a login theme of the platform's
Keycloak image); an empty value SHALL leave it with the realm's theme. The realm's
login theme SHALL stay `fusion` for every other client. The upgrade SHALL set the
attribute to the configured value on every run, as it sets the client's other security
settings.

#### Scenario: An operator's sign-in page looks like XANA

- **WHEN** an authorization request for the operator client is sent with the default values
- **THEN** Keycloak answers with the sign-in form of the theme `xana`: its styles come from the theme's resources (`/resources/…/login/xana/`), and its title is "Sign in to XANA"

#### Scenario: Other clients keep the realm's theme

- **WHEN** an authorization request for another client of the realm, such as Keycloak's account console, is sent
- **THEN** Keycloak answers with the sign-in form of the theme `fusion`, and the page has none of the theme `xana`'s resources

#### Scenario: The realm's login theme stays fusion

- **WHEN** the platform is rendered with the default values
- **THEN** the realm import's `loginTheme` is `fusion`, and only the operator client has the attribute `login_theme`

#### Scenario: An upgrade sets the operator client's login theme

- **WHEN** the operator client exists without the attribute `login_theme`, or with another value, and the chart is upgraded
- **THEN** afterwards the attribute is the value of `keycloak.xanaOperator.loginTheme`, and the client's secret is unchanged

### Requirement: The XANA login theme covers an operator's pages

The theme `xana` SHALL show XANA's name, mark and colours on every page an operator can
reach in a sign-in through the operator client: the sign-in form ("Sign in to XANA"),
the new-password page of a temporary password ("Set your own password to continue to
XANA"), the error, information and expired-sign-in pages and the sign-out confirmation.
It SHALL load nothing from outside Keycloak.

#### Scenario: A temporary password is replaced on a XANA page

- **WHEN** a user with a temporary password signs in through the operator client
- **THEN** the page that asks for a new password is of the theme `xana` and says "Set your own password to continue to XANA"

#### Scenario: The theme loads nothing from outside

- **WHEN** a page of the theme `xana` is rendered
- **THEN** every style, script and image it names is under Keycloak's own `/resources/` path, its fonts are the system's, and it offers no "forgot password" or "register" link that the realm does not allow

### Requirement: XANA's client for user management has only user rights

The realm SHALL contain a confidential client `xana-user-admin` with a service account
and no browser or password sign-in. Its service account SHALL hold exactly
`realm-management`'s `manage-users`, no role of any other client and no realm role but
Keycloak's default role of the realm; in particular neither `view-clients`,
`view-realm`, `query-clients`, `realm-admin` nor any data role.

#### Scenario: The user-admin client cannot read any client's secret

- **WHEN** a token of `xana-user-admin` reads the secret of `xana`, `xana-operator`, `scorpio` and its own client (`GET /clients/{id}/client-secret`), reads those clients' representations (`GET /clients/{id}`), or searches the clients by client ID (`GET /clients?clientId=xana`)
- **THEN** Keycloak refuses every secret and representation read with `403`, and the search answers no client, so no answer carries a secret

#### Scenario: The user-admin client cannot grant admin roles it does not hold

- **WHEN** a token of `xana-user-admin` tries to give a user the `realm-management` role `realm-admin`, `manage-realm`, `manage-clients`, `view-clients`, `view-realm` or `impersonation`
- **THEN** Keycloak refuses it, and the user's roles are unchanged

#### Scenario: The user-admin client cannot impersonate

- **WHEN** a token of `xana-user-admin` asks to impersonate a user (`POST /users/{id}/impersonation`)
- **THEN** Keycloak refuses it with `403`

#### Scenario: The user-admin client cannot change the realm

- **WHEN** a token of `xana-user-admin` tries to create a client or a realm role
- **THEN** Keycloak refuses it

#### Scenario: The user-admin client reads no data

- **WHEN** a token of `xana-user-admin` reads an entity from the broker
- **THEN** the broker refuses it

### Requirement: The user-admin client can do what XANA's user management does

With only `manage-users`, `xana-user-admin` SHALL be able to make every call of XANA's
user management: manage users, their passwords, sessions and role mappings, and find the
roles to assign through the user's available role mappings
(`GET /users/{id}/role-mappings/realm/available` for realm roles,
`GET /ui-ext/available-roles/users/{id}` for client roles, with each role's id and its
client's id).

#### Scenario: The user-admin client creates a user with a factory role

- **WHEN** a token of `xana-user-admin` creates a user in the realm, finds `scorpio`'s `Factory-Reader` and `fuseki`'s `Factory-Reader` with `GET /ui-ext/available-roles/users/{id}` and `kms-admin` with `GET /users/{id}/role-mappings/realm/available`, and gives the user the three roles
- **THEN** Keycloak accepts every call, and the user's token for `scorpio` carries `Factory-Reader` and `kms-admin`

#### Scenario: The user-admin client manages a user's lifecycle

- **WHEN** a token of `xana-user-admin` sets a temporary password of a user it created, disables and enables the user, ends the user's sessions, removes a role it gave and deletes the user
- **THEN** Keycloak accepts every call

### Requirement: The XANA clients' credentials are in Secrets

The id and secret of `xana` SHALL be in the Secret `keycloak-client-secret-xana`, and
those of `xana-user-admin` in `keycloak-client-secret-xana-user-admin`, both in the
platform's namespace with the keys `CLIENT_ID` and `CLIENT_SECRET`. Each Secret SHALL
keep its secret across upgrades.

#### Scenario: Both Secrets give working credentials

- **WHEN** a token is fetched with the client-credentials grant and the id and secret of each Secret
- **THEN** Keycloak issues a token for `xana` and one for `xana-user-admin`

#### Scenario: The secret survives an upgrade

- **WHEN** the chart is upgraded
- **THEN** both Secrets hold the same `CLIENT_SECRET` as before, and the clients accept them

### Requirement: An existing realm gets the clients without other changes

On an existing realm, the upgrade SHALL create `xana` and `xana-user-admin` if missing, with
the secrets from their Secrets, and give their service accounts the roles above where they
lack them. It SHALL change no setting or secret of either client if it exists, but `xana`'s
audience and the client scopes `basic` and `kc-admin-api`, and remove no client, role, user
or role mapping but the service accounts' extra roles (next requirement). Repeating the
upgrade SHALL change nothing further.

#### Scenario: Upgrading a platform without the clients

- **WHEN** the chart is upgraded on a platform whose realm has neither client
- **THEN** both clients exist afterwards with the roles above, and fetching a token with each Secret's credentials succeeds

#### Scenario: Upgrading a platform whose xana lacks Subscriber

- **WHEN** the chart is upgraded on a platform whose client `xana` exists and whose service account holds only `scorpio`'s `Factory-Reader`
- **THEN** the service account holds `Factory-Reader` and `Subscriber` afterwards, and the client's settings and secret are unchanged

#### Scenario: Upgrading twice

- **WHEN** the chart is upgraded a second time
- **THEN** the upgrade succeeds, and the clients, roles and users are as after the first upgrade

#### Scenario: A client that exists is left alone

- **WHEN** the chart is upgraded on a realm in which a client `xana` exists already
- **THEN** that client's settings and secret are unchanged, except that the audience mapper of `mqtt-broker` and the client scope `basic` are added if they were missing

### Requirement: The upgrade sets the XANA service accounts' roles exactly

Every upgrade SHALL set the role mappings of the service accounts of `xana` and
`xana-user-admin` to exactly: for `xana`, `scorpio`'s `Factory-Reader` and `Subscriber`;
for `xana-user-admin`, `realm-management`'s `manage-users`; for both, no other client
role and no realm role but Keycloak's default role. It SHALL remove every other mapping
and log each removed role, and SHALL warn about, not enable, a disabled
service-account user. It repairs; it does not prevent a grant between upgrades.

#### Scenario: Keycloak lets the user-management client give itself a data role

- **WHEN** a token of `xana-user-admin` gives its own service-account user `scorpio`'s `Factory-Admin`
- **THEN** Keycloak accepts it, and the next client-credentials token of `xana-user-admin` carries `Factory-Admin` (what the upgrade has to repair)

#### Scenario: The upgrade removes a self-granted data role

- **WHEN** the service-account user of `xana-user-admin` holds `scorpio`'s `Factory-Admin`, `fuseki`'s `Factory-Reader`, the realm role `Tenant-Admin` and `realm-management`'s `query-clients` next to `manage-users`, and the chart is upgraded
- **THEN** afterwards it holds only `manage-users` and Keycloak's default role, a `xana-user-admin` token carries no `scorpio` or `fuseki` role, and the upgrade Job's log names each of the four removed roles

#### Scenario: The upgrade removes an extra role of xana

- **WHEN** the service-account user of `xana` holds `scorpio`'s `Factory-Admin` and `realm-management`'s `manage-users` next to `Factory-Reader` and `Subscriber`, and the chart is upgraded
- **THEN** afterwards it holds only `Factory-Reader` and `Subscriber` on `scorpio` and Keycloak's default role, a `xana` token's attribute change in the broker is refused with `403`, and the log names both removed roles

#### Scenario: The upgrade does not enable a disabled service account

- **WHEN** an administrator disabled the service-account user of `xana`, and the chart is upgraded
- **THEN** afterwards it is still disabled, and the upgrade Job's log has a warning that names it

#### Scenario: The user-admin client cannot set a service account's password

- **WHEN** a token of `xana-user-admin` sets a password on the service-account user of `xana`
- **THEN** Keycloak refuses it with `400`, and the user has no password credential

### Requirement: The upgrade takes the XANA service accounts out of every group

A group's roles, and those of its parent groups, are its members' roles, and
`manage-users` may put any user in any group. Every upgrade SHALL therefore remove the
service accounts of `xana` and `xana-user-admin` from every group and log each group.

#### Scenario: The upgrade takes a service account out of a group

- **WHEN** the service-account users of `xana` and `xana-user-admin` are members of a group that holds `scorpio`'s `Factory-Admin`, or of a subgroup of it, and the chart is upgraded
- **THEN** afterwards neither is a member of any group, their effective roles are again only those of their role mappings and the default role, and the upgrade Job's log names each group they left

### Requirement: The upgrade checks the XANA service accounts' effective roles

After its removals, every upgrade SHALL compare the effective roles of the service
accounts of `xana` and `xana-user-admin`, of the realm and of every client, with the
roles that their role mappings and Keycloak's default role imply through composites,
and SHALL fail, naming the service account and each difference, if they differ.

#### Scenario: An effective role left after the removals fails the upgrade

- **WHEN** a service account still holds an effective role after the upgrade Job's removals that neither its role mappings nor the default role imply
- **THEN** the upgrade Job fails, and its log names the service account and the role

### Requirement: XANA's user management gives only its three role sets

XANA's user management, which holds the secret of `xana-user-admin`, SHALL give or
remove no role outside its three role sets (`Factory-Admin` on `scorpio` and `fuseki`;
`Factory-Reader` on both; `kms-admin`), in particular no role of `realm-management` and
not `Tenant-Admin`, and SHALL refuse such a request before any call that changes a user.

#### Scenario: XANA gives no role outside its sets

- **WHEN** a `Tenant-Admin` asks XANA to give a user `Tenant-Admin`, `Subscriber` or a role of `realm-management`
- **THEN** XANA refuses the request and makes no call that changes the user

### Requirement: XANA's user management leaves administrators, superusers and service accounts alone

XANA's user management SHALL refuse, before any call that changes the user, every change
(roles, password, enabled, sessions, deletion) of a service-account user, of a user who
holds a `realm-management` role among its direct role mappings (`realm_user` among
them), of a user who holds `Tenant-Admin` among its effective realm roles, and of the
signed-in operator. It SHALL list no service-account user.

#### Scenario: XANA does not change an administrator or a superuser

- **WHEN** a `Tenant-Admin` asks XANA to reset the password of, disable, delete or change the roles of `realm_user`, another `Tenant-Admin` holder, a service-account user or itself
- **THEN** XANA refuses the request and makes no call that changes the user

### Requirement: XANA's user management records each grant

XANA SHALL record for every change the operator, the target user and each role given or
removed, by name. Its refusals and its record cover requests through XANA only; a holder
of the secret bypasses them, which the upgrade repairs for the service accounts and
Keycloak's administration events record (`helm/keycloak-realm-security`).

#### Scenario: XANA records a grant

- **WHEN** a `Tenant-Admin` gives a user the role set `Factory-Reader` through XANA
- **THEN** XANA's audit record names the operator, the user, and `Factory-Reader` on `scorpio` and on `fuseki` as given

### Requirement: The upgrade Job keeps its credentials to itself

The upgrade Job SHALL pass no password, client secret or token as a command-line
argument: the master realm's admin password only through the environment of the login
command, and every secret or password it sends to Keycloak through stdin. Its pod SHALL
NOT mount a service-account token into the container that talks to Keycloak, and its
log SHALL hold none of the values of the Secrets it reads.

#### Scenario: The Job's script passes no secret as an argument

- **WHEN** the chart is rendered with the default values
- **THEN** the Job's script has no `--password`, `--new-password`, `--secret`, `-s secret=`, `-s credentials=` or `set-password`, it sets `KC_CLI_PASSWORD` only on the line of the login, and it has no `set -x`

#### Scenario: The Job's log holds no secret

- **WHEN** the upgrade Job has run on a platform where it created the XANA clients and the default users and `tenant-admin`
- **THEN** its log contains none of the values of `keycloak-initial-admin`, the three `keycloak-client-secret-xana*` Secrets and the `credential-iff-*` Secrets of the default users and `tenant-admin`

### Requirement: The upgrade Job runs without privileges

The upgrade Job's pod SHALL run as a non-root user with the runtime's default seccomp
profile, and each of its containers without privilege escalation, without capabilities
and with a read-only root file system, writing only to memory volumes. Its wait for
Keycloak SHALL end after 10 minutes, failing the run with a message.

#### Scenario: The Job's containers have no privileges

- **WHEN** the chart is rendered with the default values
- **THEN** the Job's pod runs as non-root with the seccomp profile `RuntimeDefault`, and each container has `allowPrivilegeEscalation` false, every capability dropped and a read-only root file system

### Requirement: The upgrade Job takes only checked values into its script

Every value of the chart's values that the upgrade Job writes into its script SHALL be
checked when the platform is rendered, against the form its use needs (a name, a port, a
path, a boolean, an event type, the operator client's URIs and login theme as above), and
rendering SHALL fail, naming the value, for any other. The Job SHALL escape every client
id, secret and password it sends to Keycloak as JSON, control characters included.

#### Scenario: The checked forms

- **WHEN** the chart is rendered
- **THEN** the realm, client, user and internal service names of the Job are letters, digits, `.`, `_` and `-`, its port digits, its path such names, its booleans `true` or `false`, and its event types upper-case letters and `_`, or the rendering fails

#### Scenario: A value with a shell character fails the rendering

- **WHEN** the platform is rendered with the realm name or a client name of the Job holding a quote, a blank or `$(…)`
- **THEN** the rendering fails with a message that names the value

### Requirement: No authorization from a user attribute

No component SHALL base an authorization decision on a token claim that Keycloak fills
from a user attribute, since `manage-users` writes every user's attributes. The claims
the platform and XANA use for authorization (the roles, `aud`, `ifric_company_id`,
`ifric_factory_id`, `role`) SHALL come from role mappings and hard-coded or audience
mappers. The realm SHALL NOT let `manage-users` store attributes its user profile does
not declare.

#### Scenario: The operator client's IFRIC claims are hard-coded

- **WHEN** the platform is rendered with `keycloak.ifric.companyId` and `keycloak.ifric.factoryId` set
- **THEN** the operator client maps `ifric_company_id` and `ifric_factory_id` with hard-coded claim mappers, and neither the operator client nor `xana` has a user-attribute mapper

#### Scenario: The user-admin client stores no undeclared attribute

- **WHEN** a token of `xana-user-admin` sets the attribute `IF_COMPANY` on a user it created
- **THEN** the user has no attribute `IF_COMPANY` afterwards

### Requirement: How to give the roles is documented

`helm/README.md` SHALL describe how the first superuser exists (`tenant-admin`, where
its one-time password is, and that Keycloak asks for a new one at the first sign-in),
how a `Tenant-Admin` gives users the roles `Factory-Admin`, `Factory-Reader` and
`kms-admin` in XANA's user management, and how an administrator gives them by hand in
Keycloak's admin console, on both `scorpio` and `fuseki` for the factory roles. It
SHALL name the Secrets of the three XANA clients.

#### Scenario: Following the documentation by hand

- **WHEN** an administrator follows the manual steps in `helm/README.md` to give a new user `Factory-Reader`
- **THEN** that user's token for `scorpio` carries `Factory-Reader` and the broker lets the user read an entity

### Requirement: The operator client's login theme is documented

`helm/README.md` SHALL describe the login theme `xana` of the operator client: which
pages it covers, that every other client keeps the realm's theme `fusion`, the value
`keycloak.xanaOperator.loginTheme`, and how to switch it off (empty, the realm's theme)
or to choose another theme of the Keycloak image.

#### Scenario: Switching the theme off by the documentation

- **WHEN** an administrator sets `keycloak.xanaOperator.loginTheme` to an empty value as `helm/README.md` says, and upgrades the chart
- **THEN** a sign-in through the operator client shows the realm's theme `fusion`

### Requirement: The default users are documented

`helm/README.md` SHALL list each default user, `tenant-admin` and `realm_user` with its
purpose, its roles and the command that reads its password from its Secret; how to turn
the default users and the tenant admin off; how to unlock a locked account; and which
redirect URIs the operator client needs outside the local environment.

#### Scenario: Reading a default user's password by the documentation

- **WHEN** an administrator runs the command that `helm/README.md` gives for `factory-reader` on a platform whose realm the chart created
- **THEN** it prints the password of `credential-iff-factory-reader`, and `factory-reader` signs in with it

### Requirement: The tenant admin's one-time password is documented

`helm/README.md` SHALL describe how to reset the tenant admin's one-time password in
Keycloak's admin console and with `kcadm.sh` in the Keycloak pod, the password read from
stdin; that the upgrade warns while it is unused and empties the Secret once it was
used; and how to issue a new one (delete the Secret, upgrade, set the new value as the
temporary password).

#### Scenario: Resetting the tenant admin's one-time password

- **WHEN** an administrator follows the `kcadm.sh` steps of `helm/README.md` to reset the password of `tenant-admin`
- **THEN** `tenant-admin` has a temporary password and the required action `UPDATE_PASSWORD`, and signs in with it once to set an own password

### Requirement: Who can read the identity Secrets is documented

`helm/README.md` SHALL list who can read the Secrets of the default users, the tenant
admin and the XANA clients: cluster administrators and subjects with Kubernetes' `admin`
or `edit` role in the namespace, the ServiceAccounts `kms-deployer` and
`beamservices-operator`, and Velero, whose backups hold every Secret labelled
`velero-backup: "true"`. It SHALL say that the default users are on only in the local
environment.

#### Scenario: An installation sees who holds the passwords

- **WHEN** an administrator reads the default users' part of `helm/README.md`
- **THEN** it names the readers above and the backup, and the value that turns the users on

### Requirement: Default users that existed before are documented

`helm/README.md` SHALL say that the password in a default user's or `tenant-admin`'s
Secret does not apply to a user that existed before the chart created it or whose
password was changed; how to see this in the upgrade Job's log; and how to make the
Secret's password apply (with `kcadm.sh` in the Keycloak pod or in the admin console) or
to have the next upgrade recreate the user with it (by deleting the user).

#### Scenario: Making a Secret's password apply to an existing user

- **WHEN** `factory-admin` existed before the upgrade with another password, and an administrator follows the `kcadm.sh` steps of `helm/README.md` to set the password of its Secret
- **THEN** `factory-admin` signs in with the password of `credential-iff-factory-admin`

### Requirement: Every token names its user by id

An access token of any client the platform or an installation defines in the realm SHALL carry the
user's id as `sub`, on a new realm and, after the upgrade, on an existing one. The upgrade SHALL
add it to every client whose tokens lack it, also to a client the platform did not create, and SHALL
change no other claim.

#### Scenario: Password sign-ins

- **WHEN** a user signs in with a password through `scorpio` and through `device`
- **THEN** each access token's `sub` is the user's id in the realm

#### Scenario: A browser sign-in

- **WHEN** a user signs in through `alerta-ui`
- **THEN** the access token's `sub` is the user's id in the realm

#### Scenario: A device's token

- **WHEN** a device is onboarded and renews its token
- **THEN** both tokens carry `sub`, and `device_id` and `gateway` as before

#### Scenario: An installation's own client

- **WHEN** the realm has a client made by hand whose tokens lack `sub`, and the chart is upgraded twice
- **THEN** its tokens carry `sub` after the first run, and the second run changes nothing

### Requirement: The user-admin client reaches the admin API

A token of `xana-user-admin` SHALL be accepted by Keycloak's admin API on a new and on an upgraded
realm, without any role but `manage-users`. A token of a client that is not meant for the admin API
SHALL be refused there.

#### Scenario: XANA's user management on a new platform

- **WHEN** the platform is installed, and a token of `xana-user-admin` lists the realm's users and a user's available roles
- **THEN** Keycloak answers both

#### Scenario: XANA's user management after an upgrade

- **WHEN** a platform with Keycloak 25.0.0 is upgraded, and a token of `xana-user-admin` does the same
- **THEN** Keycloak answers both, and the client's service account holds the same roles as before

#### Scenario: A token for data is not one for administration

- **WHEN** a token of `realm_user` from the client `scorpio` is sent to the admin API
- **THEN** Keycloak refuses it with `401`
