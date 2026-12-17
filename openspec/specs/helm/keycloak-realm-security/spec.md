# helm/keycloak-realm-security Specification

## Purpose
Defines the security settings of the platform's Keycloak realm `iff` that the Keycloak
chart sets: which sign-in and administration events Keycloak records, how long an
interactive sign-in session lasts, and how Keycloak answers repeated wrong passwords.
Each setting is a Helm value an installation may change, and holds on a new realm and,
after the chart's upgrade, on a realm that existed before.

## Requirements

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

The realm SHALL record administration events, by default, with their details, so that
the event of a role mapping names the roles given, and SHALL keep them 30 days (realm
attribute `adminEventsExpiration`). Since Keycloak stores a regenerated client secret in
its event, the documented rotation of a client secret SHALL set a chosen secret instead
of regenerating one.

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

`helm/README.md` SHALL state what the realm's events hold: the IP address and attempted
username of a failed sign-in, also of an unknown user; the administrator, IP address and
representation of an administration event; no password, but a client secret
regenerated in the admin console. It SHALL state the 30 days and the readers: users with
`realm-management`'s `view-events`, the master realm's administrators, and, for user
events, readers of Keycloak's log.

#### Scenario: A failed sign-in of an unknown user is recorded with its username

- **WHEN** a password grant names a username that does not exist in the realm
- **THEN** the realm's events contain a `LOGIN_ERROR` with that username, the caller's IP address and the error `user_not_found`, and no password

#### Scenario: The user-admin client reads no events

- **WHEN** a token of `xana-user-admin` reads the realm's events or administration events
- **THEN** Keycloak refuses it with `403`

### Requirement: Interactive sessions end

An interactive sign-in session of the realm SHALL end after 8 hours without use and
after 24 hours at most, by default; remember-me SHALL stay off. These limits SHALL NOT end an
offline session, which has its own. Service accounts, which sign in with client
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
lockout SHALL never be permanent. An administrator SHALL be able to end a user's lockout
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

### Requirement: Permanent lockout has a defined meaning

`maxTemporaryLockouts` SHALL be a Helm value (default 0), set on new and existing realms,
so that an installation that turns permanent lockout on knows after how many temporary
lockouts it applies.

#### Scenario: An installation pins its temporary lockouts

- **WHEN** an installation sets `maxTemporaryLockouts` to 3, and the chart is installed or upgraded
- **THEN** the realm's `maxTemporaryLockouts` is 3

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

### Requirement: Offline sessions end

An offline session SHALL end after 30 days without use, and at the latest 365 days after the
sign-in for the client `device` and 30 days after it for every other client, by default. Each of
the three limits SHALL be a Helm value, set on a new realm and, by the upgrade, on an existing one.

#### Scenario: A device renews its token within the limit

- **WHEN** a device renews its token again and again within its maximum
- **THEN** Keycloak answers each time with a token that carries the device's `device_id`

#### Scenario: A device past its limit

- **WHEN** a device renews its token after its maximum has passed, however often it did so before
- **THEN** Keycloak refuses with `invalid_grant`, and the device must be onboarded again

#### Scenario: A tool's offline token is shorter

- **WHEN** a user signs in with a password through `scorpio` and through `device`
- **THEN** the refresh token of `scorpio` ends after at most 30 days, and the maximum of `device` is 365 days

#### Scenario: An upgrade ends what is too old

- **WHEN** the upgrade sets the limits on a realm with an offline session older than its client's maximum
- **THEN** that session can no longer be refreshed, and a younger one can

### Requirement: A device says before its sign-in ends

The device agent SHALL log a warning with the date at which the device must be onboarded again,
from 30 days before that date.

#### Scenario: The end is near

- **WHEN** a device renews its token less than 30 days before its maximum
- **THEN** its log has a warning that names the date and the onboarding

#### Scenario: The end is far

- **WHEN** a device renews its token more than 30 days before its maximum
- **THEN** its log has no such warning
