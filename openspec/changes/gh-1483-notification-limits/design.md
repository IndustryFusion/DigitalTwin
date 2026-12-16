# Design

## Context

The broker sends notifications over HTTP and MQTT. It tries a refused HTTP
connection four times in a row, and after a failed MQTT login it waits before
it logs in again (1 s, doubling to 60 s).

## Decisions

- **Limits as settings, with defaults that fit the platform.** Connecting:
  2 s. One notification, with its retries and its answer: 5 s. The
  alternative, limits for each subscription (`timeout` in CIM 009 clause
  5.2.15), leaves the choice to the client; it can be added later, below the
  broker's own limits.
- **A pause for an endpoint that doesn't answer,** as there is one for MQTT
  logins: 10 s, doubling to 5 min. Without it, every further notification
  would wait for the limit again. The more endpoints don't answer, the longer
  each of them pauses.
- **A known endpoint gets a second chance.** One that answered its last
  notification pauses only after two limits in a row, so one slow answer costs
  it that notification and no other.
- **Notifications during the pause count as failed** and aren't sent later, as
  with every failed notification today. Keeping them would need a store and
  an order of its own.
- **The same rules for both kinds of subscriptions,** to entities and to
  context sources.

## Risks

- **An endpoint that regularly needs more than 5 s** loses notifications that
  it got before. The subscription shows them as failed, and the limit is a
  setting.
