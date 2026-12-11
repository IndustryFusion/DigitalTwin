# Tasks

## 1. Bridge: the notification prefix (the fix for #1369)

- [x] 1.1 The ACL allows a factory token subscribe and publish on `notifications/<its realm>/<topic>`, with wildcards only below the realm, and on exact topics under the configured legacy prefixes. It refuses every other topic outside Sparkplug.
- [x] 1.2 The prefix and the legacy list come from the configuration and the chart (`mqtt.bridge.notificationTopicPrefix`, `mqtt.bridge.legacyNotificationTopicPrefixes`, default `xana/explorer/`).
- [x] 1.3 Unit tests in `KafkaBridge/test/lib_authServiceTest.js` cover allow and deny: Sparkplug in its realm and another; publish and subscribe on its realm's prefix, another realm's, an arbitrary topic and outside the prefix; wildcards; the legacy prefix; the configuration.
- [x] 1.4 End to end in `test/bats/test-scorpio/test-scorpio-mqtt-subscriptions.bats`: a subscription with a factory token in its MQTT endpoint delivers under `notifications/<realm>/`; an arbitrary topic and another realm's topic are refused.
- [x] 1.5 `KafkaBridge/README.md` documents the topics.

## 2. XANA: live updates under the prefix (XANA-AI-PDT)

Moved to IndustryFusion/XANA-AI-PDT#174, a XANA change.

- [x] 2.1 (moved) XANA's live-update subscription notifies, and XANA subscribes to, `notifications/<realm>/xana-explorer/<instance>`, with the realm from its token.
- [x] 2.2 (moved) On an upgrade, XANA replaces the subscription on its old topic and deletes the old one.
- [x] 2.3 (moved) XANA's tests cover the topic. Its end-to-end live-update test passes against a bridge with an empty legacy list.

## 3. Bridge: remove the legacy prefix

Moved to #1379, blocked by IndustryFusion/XANA-AI-PDT#174.

- [x] 3.1 (moved) Once a XANA release with task 2 is deployed, the default legacy list becomes empty in the bridge's configuration and the chart, and the code path for it is removed.
- [x] 3.2 (moved) The unit tests and the README drop the legacy prefix; the end-to-end suite still passes.

## 4. Contract

- [x] 4.1 `contracts/context-broker` holds the requirements "MQTT notification topics" and "Other MQTT topics refused to factory tokens" (this change's delta), and the archive merges them into the main spec.
