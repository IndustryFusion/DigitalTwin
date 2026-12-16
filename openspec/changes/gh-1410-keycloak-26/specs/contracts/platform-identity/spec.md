## MODIFIED Requirements

### Requirement: An existing realm gets the clients without other changes

On an existing realm, the upgrade SHALL create `xana` and `xana-user-admin` if they are
missing, with the secrets from their Secrets, and give their service accounts the roles
above where they lack them. It SHALL change no setting or secret of an existing `xana`
or `xana-user-admin` but `xana`'s audience and the client scopes `basic` and
`kc-admin-api`, and remove no client, role, user or role
mapping but the service accounts' extra roles (next requirement). Repeating the upgrade
SHALL change nothing further.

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

## ADDED Requirements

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
