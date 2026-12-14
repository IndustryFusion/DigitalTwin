# helm/keycloak-realm-security Specification

## Purpose

Defines the security settings of the platform's Keycloak realm `iff` that the Keycloak
chart sets: which sign-in and administration events Keycloak records, how long an
interactive sign-in session lasts, and how Keycloak answers repeated wrong passwords.
Each setting is a Helm value an installation may change, and holds on a new realm and,
after the chart's upgrade, on a realm that existed before.

## ADDED Requirements

### Requirement: Security events are recorded

The realm SHALL record, by default, the user events of signing in and out, failed
sign-ins, failed token exchanges and refreshes, failed client authentications and
changes to a user's password, e-mail, profile or second factor, and SHALL keep them for
30 days. Successful token refreshes and client sign-ins SHALL NOT be recorded by
default, since devices and services make them every few minutes.

#### Scenario: A failed sign-in is recorded

- **WHEN** a user of the realm signs in with a wrong password
- **THEN** the realm's events contain a `LOGIN_ERROR` for that user

### Requirement: Administration events are recorded with what was changed

The realm SHALL record administration events (who changed which user, role, client or
setting), by default, with their details, so that an event of a role mapping names the
roles given, and SHALL keep them 30 days (realm attribute `adminEventsExpiration`).
Keycloak strips passwords and client secrets from the representations of user and client
writes; a regenerated client secret is stored in its event, so the documented rotation
of a client secret SHALL set a chosen secret instead of regenerating one.

#### Scenario: A role grant names the role

- **WHEN** a token of `xana-user-admin` gives a user `scorpio`'s `Factory-Reader`
- **THEN** the realm's administration events contain the role mapping with the client of `xana-user-admin` as the administrator and `Factory-Reader` in its representation

#### Scenario: No password is in an administration event

- **WHEN** a user is created with a temporary password, given a password with `PUT /users/{id}` and reset through `reset-password`, each through the admin API
- **THEN** the realm's administration events contain the three changes, and none of them holds the password

#### Scenario: Setting a client secret stores no secret

- **WHEN** an administrator sets a client's secret as `helm/README.md` documents for a rotation
- **THEN** the administration event of the change does not hold the secret

#### Scenario: A new platform has the event settings

- **WHEN** the platform is installed with the default values
- **THEN** the realm's event settings have user events on with an expiration of 30 days, the event types above, administration events on with their details, and the realm's attribute `adminEventsExpiration` is 2592000

### Requirement: What the events hold is documented

`helm/README.md` SHALL state what the realm's events hold: for a failed sign-in the IP
address and the attempted username, also of a user that does not exist; for an
administration event the administrator, its IP address and the representation of the
change; that no event holds a password, and that a client secret regenerated in the
admin console is stored in its event; that both kinds are kept 30 days; and that they
are read by users of the realm with `realm-management`'s `view-events`, by the master
realm's administrators and, for user events, by whoever reads Keycloak's log.

#### Scenario: A failed sign-in of an unknown user is recorded with its username

- **WHEN** a password grant names a username that does not exist in the realm
- **THEN** the realm's events contain a `LOGIN_ERROR` with that username, the caller's IP address and the error `user_not_found`, and no password

#### Scenario: The user-admin client reads no events

- **WHEN** a token of `xana-user-admin` reads the realm's events or administration events
- **THEN** Keycloak refuses it with `403`

### Requirement: Interactive sessions end

An interactive sign-in session of the realm SHALL end after 8 hours without use and
after 24 hours at most, by default; remember-me SHALL stay off. Offline sessions SHALL
keep their limits (30 days without use, no maximum), so that a device, whose refresh
token is an offline token, stays connected. Service accounts, which sign in with client
credentials and get no refresh token, SHALL NOT be affected.

#### Scenario: A new platform has the session limits

- **WHEN** the platform is installed with the default values
- **THEN** the realm's SSO session idle timeout is 28800 seconds, its maximum lifespan 86400 seconds, remember-me is off, and the offline session idle timeout is 2592000 seconds

#### Scenario: An idle session cannot be refreshed

- **WHEN** a user signs in to a client of the realm whose refresh token is not an offline token, and the token is refreshed only after the session's idle timeout has passed
- **THEN** Keycloak refuses the refresh, and the user must sign in again

#### Scenario: A device keeps an offline token

- **WHEN** a device user signs in with the device client, as the device onboarding does
- **THEN** the refresh token Keycloak issues is an offline token, whose session the SSO session limits do not end

### Requirement: Repeated wrong passwords lock an account for a while

The realm SHALL protect its users against password guessing, by default: after 10
failed sign-ins of one user, Keycloak SHALL refuse every sign-in of that user, even
with the right password, for a wait that starts at 60 seconds, grows with further
failures up to 15 minutes, and whose failure count is forgotten after 12 hours. The
lockout SHALL never be permanent. `maxTemporaryLockouts` SHALL be a value too (default
0), so that an installation that turns permanent lockout on knows after how many
temporary lockouts it applies. An administrator SHALL be able to end a user's lockout
at once.

#### Scenario: Too many wrong passwords lock the account

- **WHEN** a user's password is given wrongly as many times as the failure factor
- **THEN** a sign-in with the right password is refused, and the admin API reports the user as temporarily disabled

#### Scenario: An administrator unlocks the account

- **WHEN** an administrator clears the user's brute-force state through the admin API
- **THEN** the user signs in with the right password

#### Scenario: A new platform has the brute-force settings

- **WHEN** the platform is installed with the default values
- **THEN** the realm has brute-force protection on, permanent lockout off, `maxTemporaryLockouts` 0, a failure factor of 10, a wait increment of 60 seconds, a maximum wait of 900 seconds and a failure reset time of 43200 seconds

### Requirement: The settings are configurable per installation

Each of the settings above SHALL be a Helm value of the platform, with the defaults
above, so that an installation can choose other limits, event types or brute-force
parameters without changing the chart.

#### Scenario: An installation chooses its own limits

- **WHEN** an installation sets other values for the session limits, the event types or the failure factor
- **THEN** the realm import and the upgrade both apply those values

### Requirement: An upgraded realm gets the settings

On a platform whose realm exists, upgrading the Keycloak chart SHALL set the settings
above to the configured values, also when they were set otherwise by hand. It SHALL
change no other setting of the realm, in particular not its event listeners. Repeating
the upgrade SHALL change nothing further.

#### Scenario: Upgrading a platform with the old session limits

- **WHEN** the chart is upgraded on a platform whose realm has the SSO session limits of 10 years, no events and no brute-force protection
- **THEN** afterwards the realm has the configured session limits, event settings and brute-force settings, and its event listeners, its other settings, clients and users are unchanged

#### Scenario: Upgrading twice

- **WHEN** the chart is upgraded a second time with the same values
- **THEN** the realm's settings are as after the first upgrade
