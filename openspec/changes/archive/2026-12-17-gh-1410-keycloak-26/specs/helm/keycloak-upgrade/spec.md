# helm/keycloak-upgrade Specification

## Purpose
Defines which Keycloak the platform runs and what an installation can rely on when its
Keycloak is upgraded: what survives, which address its tokens name, and the way back.

## ADDED Requirements

### Requirement: The platform runs one supported Keycloak version

The platform SHALL run Keycloak 26.8.3 or a later patch of 26.8, with the server and the
operator of the same version, on an online and on an offline installation.

#### Scenario: Server and operator have the same version

- **WHEN** the platform is installed
- **THEN** the Keycloak server and the Keycloak operator report the same version, 26.8.3 or a later 26.8 patch

#### Scenario: An offline installation has everything

- **WHEN** the offline files are prepared and the operators are installed from them
- **THEN** every Keycloak resource definition and image of that version comes from the local files and registry

### Requirement: Tokens keep their issuer

The issuer of the realm's tokens SHALL be the same after the upgrade as before, for a token
fetched through the ingress and for one fetched inside the cluster. Behind an `https` ingress it
SHALL begin with `https`.

#### Scenario: An https installation

- **WHEN** a client fetches a token through an ingress that forwards `X-Forwarded-Proto: https`
- **THEN** the token's issuer is `https://<domain name>/auth/realms/iff`

#### Scenario: A forged host is ignored

- **WHEN** a request carries an `X-Forwarded-Host` that is not the configured domain name
- **THEN** the issuer still names the configured domain name

### Requirement: An upgrade from 25.0.0 keeps users, clients and device sign-ins

Upgrading an installation from Keycloak 25.0.0 SHALL keep its users, passwords, roles, role
mappings, clients and client secrets. An offline token issued before SHALL stay usable unless
its session is older than the configured limits.

#### Scenario: A user signs in as before

- **WHEN** a user of the realm signs in after the upgrade with the password from before
- **THEN** Keycloak issues a token with the same roles as before

#### Scenario: A device goes on

- **WHEN** a device that was onboarded before the upgrade renews its token afterwards
- **THEN** it gets a token with its `device_id` and `gateway`, without being onboarded again

#### Scenario: Every client works

- **WHEN** a token is fetched for each client of the realm with the credentials from before
- **THEN** Keycloak issues it, and the component it is for accepts it

### Requirement: There is a tested way back

The platform SHALL provide a script that dumps Keycloak's database alone and restores it. After a
restore, the previous Keycloak version SHALL work with the state of the dump. The script SHALL
refuse to restore while a Keycloak server runs, and write a dump only its owner can read.

#### Scenario: Going back to the previous version

- **WHEN** the database is dumped, the installation is upgraded, and the dump is restored with the previous server and operator installed again
- **THEN** the users and devices from before the dump sign in and renew their tokens

#### Scenario: A restore under a running server

- **WHEN** the restore is started while a Keycloak server runs
- **THEN** it stops with a message that says so, and the database is unchanged

#### Scenario: Other databases are left alone

- **WHEN** a dump is restored
- **THEN** no other database of the platform is changed

### Requirement: The login themes work

Every stylesheet, script and image a sign-in page of the themes `fusion` and `xana` names SHALL be
served.

#### Scenario: The sign-in pages load completely

- **WHEN** the sign-in page of `alerta-ui` (theme `fusion`) and of `xana-operator` (theme `xana`) is opened
- **THEN** every resource the page names is answered with `200`

### Requirement: The upgrade is documented

`helm/README.md` SHALL give the order of the steps with the dump first, how long nobody can sign in,
what survives and what ends, the way back, that the previous version must not run on the upgraded
database, and what an installation's own clients of the admin API need.

#### Scenario: Listing the sign-ins the limits end

- **WHEN** an operator follows the README before the upgrade
- **THEN** a command lists the offline sign-ins of every client, devices and tools, that are older than the client's new limit
