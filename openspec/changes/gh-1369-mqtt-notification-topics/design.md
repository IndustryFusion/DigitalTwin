# Design

## Context

EMQX asks the MQTT bridge (`KafkaBridge/lib/authService`) whether a client may
connect (`/auth`) and use a topic (`/acl`). When a client signs in with a
token holding `Factory-Admin` or `Factory-Reader` on the `scorpio` client,
`/auth` records it under `_factory_reader/<clientid>`, with the token's realm
(the last segment of its issuer). Both roles get the same entry.

Scorpio sends an MQTT notification as an MQTT client of its own. It connects
with the user and token of the subscription's endpoint and publishes to the
endpoint's topic. So on a notification topic a factory token needs publish
for Scorpio, and subscribe for the subscriber.

## Decisions

- **Realm-scoped prefix `notifications/<realm>/…`.** The realm in the topic
  is checked against the realm of the token, as the Sparkplug rule already
  does with `spBv1.0/<realm>/…`. One documented place serves every MQTT
  consumer, and no application's name enters the contract. The alternative,
  an allow-list of application prefixes, was rejected: it carries no realm,
  so any factory token of any realm could publish on or read another realm's
  topics if it guessed them.
- **Wildcards only below the realm.** A subscriber may take every
  notification of its realm (`notifications/iff/#`), never those of other
  realms (`notifications/#`, `notifications/+/…`).
- **A legacy prefix list for the transition, exact topics only.** XANA's live
  updates publish on `xana/explorer/<instance>` today. The list (default
  `xana/explorer/`) keeps them working until XANA has moved. Since these
  topics carry no realm, the list accepts no wildcards. The list is
  configuration (`mqtt.bridge.legacyNotificationTopicPrefixes`), so a
  deployment can empty it as soon as its XANA has moved.
- **Factory-Admin and Factory-Reader stay equal here.** Telling them apart
  needs a different `/auth` record. It is out of scope; a later change can
  narrow Factory-Reader further.

## Migration

1. The bridge with the prefix and the legacy list ships (the fix for #1369).
   XANA keeps working on its legacy topic.
2. XANA moves its subscription's endpoint and its own subscription to
   `notifications/<realm>/xana-explorer/<instance>`. It takes the realm from
   its token, renews the subscription, and deletes the old one.
3. Once every deployment runs the moved XANA, the legacy list is removed from
   the bridge's default configuration and from the chart. A deployment that
   still needs it can set the chart value until then.

## Risks

- **A subscriber that uses another topic stops receiving notifications**
  after step 1. Today only XANA does, and it is covered by the legacy list.
- **A XANA without its realm in the topic** fails after step 3. Step 3 waits
  for the XANA release, and its task says so.
