# Proposal

Issue: #1483

## Why

The context broker used the time limits its libraries set by default for the
connections of notifications. The contract says nothing about time limits,
and an installation can't set them.

## What Changes

- **Broker contract:** a notification has time limits, as settings of the
  broker with defaults. A notification that reaches a limit counts as failed
  in its subscription, like a refused one. An endpoint that doesn't answer
  pauses for a while before the next attempt.
- **The broker's fork** gets the limits; the platform builds that commit.
- **The chart** passes the settings on, and its README describes them.

## Capabilities

### Modified Capabilities

- `contracts/context-broker`: "A failed notification shows in its
  subscription" covers reached time limits; a new requirement states the
  limits and the pause.

## Impact

- **Contract between components:** yes, `contracts/context-broker`.
- **Components:** the broker's fork (IndustryFusion/ScorpioBroker),
  `test/build-local-platform.sh`, the chart `scorpio`, the broker contract
  test.
- **Subscribers:** an endpoint has to answer a notification within the limit,
  5 s by default. One that needs longer has to take the notification first and
  work on it afterwards.

## Out of Scope

- The order in which the broker sends notifications.
- Sending failed notifications again later.
