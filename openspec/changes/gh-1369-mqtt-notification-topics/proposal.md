# Proposal

Issue: #1369

## Why

An NGSI-LD subscription can notify over MQTT. Its endpoint
`mqtt://<user>:<token>@<broker>/<topic>` carries a token, and Scorpio
publishes each notification to `<topic>` with it. For a subscriber signed in
with a `Factory-Admin` or `Factory-Reader` token, the MQTT bridge's ACL
decides which topics that works on. XANA's live updates rely on it.

The broker contract (`contracts/context-broker`, "Subscriptions and
notifications") names MQTT endpoints but no topic. So the ACL had no contract
to follow. It let a factory token subscribe and publish on any topic outside
Sparkplug, in any realm (#1369). A role meant for reading could publish
anywhere.

The bridge fix for #1369 narrows the ACL to a realm-scoped prefix, as decided
on the issue, and documents it in the bridge's README. This change puts the
same contract into the broker contract. It also plans the two follow-ups the
decision implies:

- XANA moves its live-update topic under the prefix;
- the transitional legacy prefix is then removed.

## What Changes

- **Broker contract:** two new requirements, "MQTT notification topics" and
  "Other MQTT topics refused to factory tokens". A
  subscriber with a `Factory-*` token uses MQTT notification topics under
  `notifications/<realm>/…`, `<realm>` being the realm of its token:
  - subscribe and publish there are allowed, with wildcards only below the
    realm;
  - any other topic outside Sparkplug, another realm, or a wildcard over
    realms is refused;
  - a configured list of legacy prefixes (default `xana/explorer/`) is
    accepted for exact topics only, until it is removed.
- **XANA** (a separate change in XANA-AI-PDT): its live-update subscription
  notifies `notifications/<realm>/xana-explorer/<instance>`, and it subscribes
  there.
- **Bridge, after XANA has moved:** the legacy prefix list is removed, from
  the default configuration and from the chart.

Not changed: the Sparkplug rules. Also unchanged: Factory-Admin and
Factory-Reader get the same rights on these topics.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `contracts/context-broker`: adds the requirements "MQTT notification topics" and "Other MQTT topics refused to factory tokens".

## Impact

- `openspec/specs/contracts/context-broker/spec.md`.
- `KafkaBridge/lib/authService/acl.js`, its configuration and the chart values
  `mqtt.bridge.notificationTopicPrefix` and
  `mqtt.bridge.legacyNotificationTopicPrefixes`. The first part is the fix for
  #1369; the removal of the legacy list is a task here.
- XANA-AI-PDT's live updates: the topic, in a
  XANA change.
- Clients that notify or subscribe on other topics with a factory token are
  refused. Only XANA's live updates do so today, under the legacy prefix.
