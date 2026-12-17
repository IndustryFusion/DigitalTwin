# helm/keycloak-account-console Specification

## Purpose
Defines what a user of the platform's realm can see and do with their own account in Keycloak's
account console, and that nothing else is possible past the console either.

## ADDED Requirements

### Requirement: Users change their password in the account console

The account console of the realm SHALL open for every user of the realm, with the platform's logo, and
let the user change their password. This SHALL hold also for a user without any account role, such as
those of the realm import.

#### Scenario: Changing the password

- **WHEN** a user opens the account console, chooses *Signing in* and *Update*, and sets a new password
- **THEN** the new password signs in and the old one does not

#### Scenario: The first sign-in

- **WHEN** a user with a one-time password opens the account console and signs in
- **THEN** Keycloak asks for a new password and then shows the console, also when the user has no email

#### Scenario: Devices stay signed in

- **WHEN** a user who has onboarded a device changes their password without ticking "Sign out from other devices"
- **THEN** the device still renews its token

### Requirement: Users change nothing else

A user SHALL see their user name, name and email in the console and SHALL NOT be able to change them,
neither there nor through the account API nor with a sign-in address that names an action. A user SHALL
NOT be able to delete their account or link another one, nor, unless the installation allows it (next
requirement), set up or remove a second factor or passkey.

#### Scenario: Name and email are read-only

- **WHEN** a user tries to change their email in the console, through the account API and with `kc_action=UPDATE_PROFILE`
- **THEN** none of the three changes it

#### Scenario: No second factor and no deletion

- **WHEN** a user opens a sign-in address with `kc_action=CONFIGURE_TOTP` or `kc_action=delete_account`
- **THEN** Keycloak offers neither, and the account is unchanged

### Requirement: An installation may allow second factors

The Helm value `keycloak.account.secondFactors` SHALL list the second factors and passkeys users may set
up, none by default. The realm SHALL allow exactly the listed ones, on a new realm and after every
upgrade, and their removal when the list is not empty. A name that is not a second factor of Keycloak
SHALL fail the rendering.

#### Scenario: The default

- **WHEN** the platform is installed or upgraded with the default values
- **THEN** the console offers no second factor, and a sign-in address that names one starts nothing

#### Scenario: One-time codes are allowed

- **WHEN** an installation lists `CONFIGURE_TOTP` and upgrades the chart twice
- **THEN** a user can set up a one-time code and no passkey, after both upgrades

### Requirement: The console ends no device sign-in

A token of the account console SHALL NOT be able to end sessions, whatever roles its user holds. A user
who was not given `manage-account` by an administrator SHALL NOT be able to do it with a token of
another client either.

#### Scenario: Ending all sessions

- **WHEN** a user's console token asks the account API to end all sessions, also of a user who holds `manage-account`
- **THEN** Keycloak refuses it, and a device the user has onboarded still renews its token

### Requirement: Administrators still change users

An administrator and a client with `manage-users` SHALL still be able to change a user's name, email and
password.

#### Scenario: XANA's client changes a user

- **WHEN** a token of `xana-user-admin` changes a user's email and name through the admin API
- **THEN** Keycloak accepts it, and the user has the new values

### Requirement: An existing realm gets the same

Upgrading the chart SHALL set all of this on an existing realm. It SHALL keep the installation's own
profile attributes and their settings, and every role given to a user directly. Repeating the upgrade
SHALL change nothing further.

#### Scenario: Upgrading a realm with an attribute of its own

- **WHEN** the chart is upgraded twice on a realm whose user profile has another attribute that users may edit
- **THEN** users can still edit that attribute and no longer their name and email, and the second run changes nothing

### Requirement: The way to the own password is documented

`helm/README.md` SHALL say where a user changes their password, what happens at the first sign-in, what
"Sign out from other devices" does to devices, who changes a name or email, and what allowing a second
factor means for onboarding a device.

#### Scenario: Following the README

- **WHEN** a new user follows the README with a one-time password
- **THEN** they have a password of their own and see the console
