# Proposal: an account console for password changes

Issue: #1496

## Why

A user who opens Keycloak's account console of realm `iff` sees a notice instead of the console, and
`helm/README.md` sends users there for their first sign-in. The maintainer decided for 1.0: the page
gets fixed, and only password changes are allowed there.

There are two faults, not one (measured on 26.8.3, design "Measured"):

- The account theme `fusion` has the parent `base`, which has no console.
- The console's own client `account-console` has no client scopes in this realm. With a working theme
  it would show "Something went wrong", because its token carries no rights.

A console that simply worked would also allow too much. With Keycloak's defaults a user can change
their email and name, set up a second factor, and end **every** session of theirs with one button,
the sign-ins of their devices included. Each of those devices would have to be onboarded again.

## What Changes

- The account theme `fusion` builds on Keycloak's `keycloak.v3`, with the platform's logo. Its menu
  shows *Personal info* and *Signing in*. The old stylesheet and images go.
- `account-console` gets the client scopes it needs, and itself gives every user the right to see
  their account there. It can never carry the right to change it.
- A user sees their name and email and cannot change them. Administrators and the admin API, which
  XANA uses, still can.
- The realm's default role and, on a new realm, `realm_user` no longer hold `manage-account`.
- Users cannot set up or remove second factors and passkeys, nor link accounts. A Helm value allows
  second factors and passkeys by name, for an installation that uses them.
- The realm import sets all this on a new realm, the Job `keycloak-xana-identity` on an existing one.
- `helm/README.md` says where users change their password and describes the first sign-in.

Not part of this change: a second factor for the platform's own users, which would be a feature of its
own.

## Capabilities

### New Capabilities

- `helm/keycloak-account-console`: what a user can see and do with their own account.

### Modified Capabilities

None. `contracts/platform-identity` keeps its requirements; the admin API is not restricted.

## Impact

- `Keycloak/themes/theme/fusion/account`, `helm/charts/keycloak` (realm import, Job, a value),
  `test/bats-unit`, `test/bats/test-keycloak`, `helm/README.md`.
- A user who wants another name or email asks an administrator, as today.
- A user without an email or a name can sign in with their password; before, Keycloak refused the
  password sign-in with "Account is not fully set up".
- On an existing platform, a user who was given `manage-account` directly keeps it, `realm_user` for
  example. It has no effect in the console; with a token of another client such a user can end their
  own sessions through the account API.
