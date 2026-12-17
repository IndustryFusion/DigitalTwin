# contracts/alert-forwarding Specification

## Purpose
Defines how Core Services forwards the alerts of `iff.alerts.bulk`, which the validation and the rules write, to `iff.alerts`, which the alerta-bridge posts to Alerta: when an alert goes out, which of its states, and what a restart keeps. An alert is identified by the key of its record: resource, event and environment.

## Requirements

### Requirement: An alert is forwarded once it has settled
Core Services SHALL forward an alert when no record of it has arrived for the quiet time, and at the latest when the maximum wait has passed since the first record that waits. It SHALL forward the newest state, and only when its severity or text differs from the state forwarded last. A record without a value SHALL count as severity `ok`. While Core Services reads a backlog, an alert SHALL wait on, up to the maximum wait. Alerts SHALL otherwise NOT wait for each other.

#### Scenario: A verdict withdrawn and set again
- **GIVEN** an alert that was forwarded as `warning`
- **WHEN** it is cleared and raised again with the same text within the quiet time
- **THEN** nothing is forwarded

#### Scenario: A false raise
- **GIVEN** an alert whose state forwarded last is `ok`
- **WHEN** it is raised and cleared within the quiet time
- **THEN** nothing is forwarded

#### Scenario: A real change
- **WHEN** an alert is raised, and no other record of it follows
- **THEN** it is forwarded once, after the quiet time, whether or not a record of another alert or a heartbeat arrives

#### Scenario: An alert that never becomes quiet
- **GIVEN** the default limits
- **WHEN** an alert gets a new text every 0.25 s for 60 s
- **THEN** it is forwarded at the latest every 10 s, each time with the newest text at that moment

#### Scenario: Core Services is behind
- **GIVEN** a backlog that holds an old and a newer state of an alert, and that takes longer than the quiet time and less than the maximum wait to read
- **WHEN** Core Services reads it
- **THEN** only the newer state is forwarded

#### Scenario: Nothing flaps
- **GIVEN** changes of an alert's severity or text that lie further apart than the quiet time
- **WHEN** they are written to `iff.alerts.bulk`
- **THEN** each is forwarded exactly once, in their order, and an unchanged repetition is not forwarded

#### Scenario: A pair further apart than the quiet time
- **WHEN** an alert is cleared and raised again after more than the quiet time
- **THEN** both states are forwarded

### Requirement: The limits are values of the chart
The quiet time and the maximum wait SHALL be values of the platform's chart, 0.5 s and 10 s by default. Core Services SHALL refuse to start, and name the value, when the quiet time is not positive or the maximum wait is shorter than the quiet time.

#### Scenario: The defaults
- **WHEN** the platform is rendered without values for them
- **THEN** Core Services gets a quiet time of 0.5 s and a maximum wait of 10 s

#### Scenario: A value that cannot work
- **WHEN** the maximum wait is set to 1 s and the quiet time to 2 s
- **THEN** Core Services does not start, and its log names both values

### Requirement: A quiet time too short for the validation is named
The quiet time SHOULD be at least four times the validation's mini-batch latency. The chart's documentation SHALL say so. Rendering the platform or the validation with a shorter quiet time SHALL print a warning that names both values, and SHALL go on.

#### Scenario: Below four times the latency
- **WHEN** the platform or the validation is rendered with a latency of 100 ms and a quiet time of 300 ms
- **THEN** a warning names both values, and the rendering succeeds

#### Scenario: The defaults fit
- **WHEN** it is rendered with the default values
- **THEN** there is no such warning

### Requirement: A restart loses no waiting alert
When it starts, Core Services SHALL read `iff.alerts.bulk` from a look-back time before the start, a value of the chart, 10 minutes by default. An alert with several records in that time SHALL be forwarded with its newest state only. An alert forwarded before the restart MAY be forwarded once more with the same state.

#### Scenario: A restart inside the wait
- **GIVEN** a raise written to `iff.alerts.bulk`
- **WHEN** Core Services is restarted before the quiet time has passed, and runs again within the look-back time
- **THEN** the raise is forwarded

#### Scenario: A raise during the restart
- **WHEN** an alert is raised while Core Services is down, and it runs again within the look-back time
- **THEN** the raise is forwarded

#### Scenario: An outage longer than the look-back time
- **WHEN** an alert is raised, no record of it follows, and Core Services runs again only after more than the look-back time
- **THEN** the raise is not forwarded

#### Scenario: An old state in the look-back time
- **GIVEN** an alert that was raised and then cleared within the look-back time
- **WHEN** Core Services starts
- **THEN** the raise is not forwarded

### Requirement: The topic holds the look-back time
The platform SHALL keep the records of `iff.alerts.bulk` for longer than the look-back time, whatever its value. Core Services SHALL refuse to start, and name both values, with a look-back time that is not longer than the maximum wait.

#### Scenario: The retention follows
- **WHEN** the platform is rendered with the default values
- **THEN** the retention of `iff.alerts.bulk` is 15 minutes
- **AND WHEN** the look-back time is set to 1 hour
- **THEN** the retention is 65 minutes

#### Scenario: A look-back that cannot work
- **WHEN** the look-back time is set to 10 s and the maximum wait is 10 s
- **THEN** Core Services does not start, and its log names both values

### Requirement: The look-back is logged
After a start, Core Services SHALL log how many alerts it read again from the look-back time and how many of them it forwarded, so that a repeated or reopened alert can be explained.

#### Scenario: The log after a start
- **WHEN** Core Services has read its look-back time
- **THEN** its log says how many alerts it read again and how many of them it forwarded
