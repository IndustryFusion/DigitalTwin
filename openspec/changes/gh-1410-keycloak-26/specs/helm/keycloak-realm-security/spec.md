## MODIFIED Requirements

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

## ADDED Requirements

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
