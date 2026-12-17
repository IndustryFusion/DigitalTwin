# Design: an account console for password changes

## Context

The console is a page of Keycloak that calls Keycloak's account API with a token of the client
`account-console`. Users have a second door to the same changes: a sign-in address with the parameter
`kc_action` starts an action such as `UPDATE_PROFILE` directly.

### Measured

On 2026-12-17 on a throwaway Keycloak 26.8.3 with the platform's realm import, through a browser:

| What | Result |
|---|---|
| Theme `fusion` today | a notice, on 25.0.0 and 26.8.3 |
| Theme `keycloak.v3`, client without scopes | "Something went wrong"; the account API answers `403` |
| The same with the client scopes `roles` and `profile` | the console opens |
| `kc_action=UPDATE_PROFILE` | no role is checked: every user could change email and name |
| `edit` of the four profile attributes for administrators only | read-only in the console, at `kc_action=UPDATE_PROFILE` and in the account API (`400`) |
| A client with `manage-users` changes email and name | `204`, changed |
| With `manage-account`: "Sign out all devices" | a device's offline sign-in ended |
| With `view-profile` only | the same is refused (`403`), the device goes on; the password can still be changed |
| Password changed in the console | the new one signs in, the old one does not, the device goes on |
| The same with "Sign out from other devices" ticked (it is not by default) | the device's sign-in ended |
| Users of the realm import (`tenant-admin`, `factory-admin`) | hold no account role, so the console would refuse them |
| The client `account-console` contributes `view-profile` itself and may carry nothing else | the console works for them and for `realm_user`; ending sessions is refused for both |
| First sign-in with a one-time password, also of a user without email and name | works, and leads to the console |
| Second factors switched off | the console offers *Update* for the password and nothing else |
| An import that names only `account-console` | fails: Keycloak creates that client itself. It works when the import names `account` too, with its roles |

## Goals / Non-Goals

**Goals:** a console that works; only the password can be changed, at every door; the same on new and
existing realms; devices stay signed in.

**Non-Goals:** second factors, self-registration, "forgot password" (it needs mail).

## Decisions

### 1. The user profile decides what can be changed, not the console

The attributes `username`, `email`, `firstName` and `lastName` get `edit` for `admin` only. Keycloak
applies this at every door. An installation's own attributes stay as they are.

*Alternative: hide the fields or take the role away.* Both leave `kc_action=UPDATE_PROFILE` open.

### 2. The console's client decides what its token may do

`account-console` gets a mapper that puts `view-profile` into every token of its own, and its role
scope holds `view-profile` only. So the console shows the account to every user, also to those of the
realm import, who hold no account role, and can end no session, also for a user who holds
`manage-account`. The password does not need a role: it is changed on Keycloak's own page, which the
console opens.

The account API also accepts tokens of other clients. Therefore the realm's default role loses
`manage-account`, and the import no longer gives it to `realm_user`; nothing uses it.

*Alternative: give every user `view-profile`.* The Job would have to change all users of a realm.

*Alternative: keep `manage-account`.* One button would end the sign-ins of all devices a user has
onboarded. It is the wrong place for that: an administrator ends one session in the admin console.

### 3. Second factors and passkeys are off unless an installation names them

`keycloak.account.secondFactors` is a list of Keycloak's actions, empty by default. Allowed are
`CONFIGURE_TOTP`, `CONFIGURE_RECOVERY_AUTHN_CODES`, `webauthn-register` and
`webauthn-register-passwordless`; another name fails the rendering. The import and the Job enable
exactly the listed ones, and `delete_credential` when the list is not empty, so that an upgrade neither
takes a chosen factor away nor leaves one behind. A list and not a switch, as an installation may want
one-time codes but no passkeys.

Without a list, the actions `CONFIGURE_TOTP`, `webauthn-register`, `webauthn-register-passwordless`,
`CONFIGURE_RECOVERY_AUTHN_CODES` and `delete_credential` are disabled, and `idp_link` always.
`delete_account` is already. The reason for the default: a user with a one-time code could no longer onboard a device, whose sign-in has no place for
it. A user who has set up a second factor before keeps it until an administrator removes it.

### 4. The theme on `keycloak.v3`, with a menu of its own

`theme.properties` names the parent and a logo in a light version, as the header is dark.
`content.json` leaves *Device activity* and *Applications* out: their buttons would only answer with an
error. This is for clarity; decisions 1 to 3 protect.

*Alternative: use `keycloak.v3` itself.* Simpler, but without the platform's logo and with those pages.

### 5. The import names both account clients; the Job changes only what is needed

The import declares `account` with its roles and `account-console`, as Keycloak creates them, because it
fails otherwise. On an existing realm the Job changes the four attributes' `edit`, the default role, the
console client's scopes, mapper and role scope and the actions, and reads them again at the end, as it
does for the limits. It changes no user: one with `manage-account` of their own keeps it. A realm that began with
Keycloak 25 does not know every action, `CONFIGURE_RECOVERY_AUTHN_CODES` for example: then nobody can
start it, and the Job registers it only when the installation lists it.

### What the console then offers

| Page | State |
|---|---|
| Personal info | shown, read-only |
| Signing in: password | on |
| Signing in: second factors, passkeys | off; those an installation names are on |
| Device activity | not in the menu; by address it lists the sessions, ending one is refused |
| Applications, groups, linked accounts | off |
| Delete account | off |

## Risks / Trade-offs

- [Keycloak changes the console's menu file] → the test opens the console and compares the menu.
- [A later Keycloak adds an action users can start] → the test compares the enabled actions with a list.
- [An installation relies on `manage-account`] → the README names it and how to give it to a user.
- [Ticking "Sign out from other devices" ends device sign-ins] → it is off by default and the README
  says so; after a stolen password it is what one wants.
