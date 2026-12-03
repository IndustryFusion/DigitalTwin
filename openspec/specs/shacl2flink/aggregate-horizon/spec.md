# shacl2flink/aggregate-horizon Specification

## Purpose
Defines the time horizon of SPARQL aggregates over attribute history: which versions of an attribute an aggregating rule or constraint counts, how its horizon and version cap are set, what the build says about them, and that Flink and the SQLite checks agree while the state stays bounded.

## Requirements

### Requirement: Aggregates over history count a window
A SPARQL rule or constraint with `GROUP BY` SHALL read every attribute it reads with its history through a window per attribute instance: the versions whose time is later than the instance's newest time minus the query's horizon, at most the newest versions up to the cap. The time of a version is its `observedAt`. A version that leaves the window SHALL be counted out by the aggregate, which stays the standard one.

#### Scenario: A version falls out
- **WHEN** an attribute instance read by a `COUNT` with horizon `PT1H` has versions observed at 10:00 and 10:30, and a version observed at 11:05 arrives
- **THEN** the count drops the 10:00 version and counts the 10:30 and 11:05 versions

#### Scenario: The boundary is exclusive
- **WHEN** a version is observed exactly one horizon before the instance's newest version
- **THEN** it is not counted, and a version observed one millisecond later is

#### Scenario: No wall clock
- **WHEN** an attribute instance gets no new version for longer than the horizon
- **THEN** its window and the aggregate's result stay as they were

#### Scenario: Every form of a pattern
- **WHEN** an aggregating query reads its aggregated attribute through a variable predicate, as a relationship from its object bound by an earlier pattern, or as the first pattern of a group in an `OPTIONAL`
- **THEN** each of them counts the versions of the window only; a variable predicate the window of every attribute it reads

#### Scenario: Different aggregates over the window
- **WHEN** a package has a `COUNT(DISTINCT …)`, a `SUM` and a `COUNT` over attribute history
- **THEN** each counts only the versions of its window, with the aggregate's usual meaning

### Requirement: The horizon of a rule
The horizon of an aggregating SPARQL rule SHALL be its `ifa:horizon` on the rule node (the object of `sh:rule`), else the `ifa:horizon` of its node shape, else the default. An aggregating SPARQL constraint SHALL take the `ifa:horizon` of its node shape, else the default. `ifa:` is `https://industry-fusion.com/aggregators/v0.9/`. Two values of `ifa:horizon` on one node SHALL stop the build.

#### Scenario: The rule node wins
- **WHEN** a node shape has `ifa:horizon "PT2H"` and its rule node `ifa:horizon "PT1H"`
- **THEN** the rule counts the versions of the last hour of each instance

#### Scenario: The node shape
- **WHEN** only the node shape has `ifa:horizon "PT2H"`
- **THEN** its rule counts the versions of the last two hours

#### Scenario: The default
- **WHEN** neither the rule node nor its node shape has `ifa:horizon`
- **THEN** the rule counts within the default horizon

#### Scenario: Two values
- **WHEN** a rule node has two values of `ifa:horizon`
- **THEN** the build stops with an error

### Requirement: The default horizon
The default horizon SHALL be `flink.aggregateHorizon` of `helm/common.yaml`, `PT24H`, else `PT24H` when the value is not set. The build option for the default horizon and the make variable `AGGREGATE_HORIZON` SHALL override it. The default SHALL be fixed in the generated job when it is generated, so a change of it takes effect only with a rebuild.

#### Scenario: Built with the defaults
- **WHEN** a package with an aggregating rule without `ifa:horizon` is built with the default helm values
- **THEN** the rule counts within 24 hours of each instance's newest version

#### Scenario: Overridden at build time
- **WHEN** the same package is built with `AGGREGATE_HORIZON=PT6H`
- **THEN** the rule counts within 6 hours

### Requirement: Horizons of a fixed length
A horizon SHALL be a duration in the form `P[nW][nD][T[nH][nM][nS]]` with at least one part, where every number may have a decimal fraction. Weeks, days, hours, minutes and seconds SHALL be accepted and rounded to milliseconds.

#### Scenario: Accepted forms
- **WHEN** a horizon is one of `PT1H`, `P1D`, `PT24H`, `P1DT12H`, `PT90S`, `PT0.5S`, `P1W` or `PT1H30M`
- **THEN** the build accepts it as 1 h, 24 h, 24 h, 36 h, 90 s, 500 ms, 7 days or 90 min

### Requirement: Horizons without a fixed length are refused
A horizon with years or months, an empty duration (`P`, `PT`, or one ending in `T`), a duration of zero length, or a text in another form SHALL stop the build with an error that names the value, on the node of any SPARQL rule or shape, whether its query aggregates or not. The same SHALL hold for the default horizon given at build time.

#### Scenario: Refused forms
- **WHEN** a horizon is one of `P1M`, `P1Y`, `PT`, `P`, `P1DT`, `PT0S`, `1H` or `soon`
- **THEN** the build stops with an error naming the value

#### Scenario: On a rule without an aggregate
- **WHEN** a rule without `GROUP BY` has `ifa:horizon "P1M"`
- **THEN** the build stops with an error naming the value

#### Scenario: A refused default
- **WHEN** the build is given the default horizon `P1M`
- **THEN** it stops with an error

### Requirement: One window per attribute and horizon
Each aggregating query SHALL read the window of its own horizon. Queries with different horizons over one attribute SHALL count different versions; queries with the same horizon over one attribute SHALL share one window in the Flink job. Both methods, `classic` and `ladder`, SHALL do so.

#### Scenario: Two horizons over one attribute
- **WHEN** a `COUNT` with horizon `PT2H` and a `COUNT` with the default `PT24H` read the same attribute instance, whose newest version is at 12:00 and whose older versions are at 08:00 and 09:00 of the same day
- **THEN** the first counts 1 and the second 3

#### Scenario: One horizon shared
- **WHEN** a `SUM` and a `COUNT` read the same attribute with the same horizon
- **THEN** both read the same window, which the Flink job plans once

#### Scenario: The ladder reads a window once
- **WHEN** a package with an aggregating rule over history is deployed with `ladder`, whose history facts are read at every level of the history ladder
- **THEN** the job holds one copy of each window and of the ladder's joins above it, and the job's plan has as many ladder joins as the build reports

### Requirement: The anchor is the instance's newest version
The window of an attribute instance SHALL be anchored on the newest time of its versions, whatever the query does with that version. A version that a `FILTER` of the query drops, and a deleted version, SHALL anchor the window and count nowhere. The anchor SHALL never move back. The README SHALL document these consequences.

#### Scenario: A filtered version anchors
- **WHEN** an attribute instance has versions observed in 2023 and a newest version observed in 2100, and a rule counts with the default horizon only the versions its `FILTER` places between 2000 and 2099
- **THEN** the window holds only the 2100 version, the `FILTER` drops it, and the rule writes no count

#### Scenario: A deleted version anchors
- **WHEN** the newest version of an attribute instance is a deletion at 13:00 and older versions are at 10:30 and 12:00
- **THEN** a rule with horizon `PT2H` counts the 12:00 version only, and the deletion is not counted

#### Scenario: The documentation
- **WHEN** a package author reads the section on the horizon in the shacl2flink README
- **THEN** it explains with an example that a version a `FILTER` drops, and a deleted version, still anchor the window

#### Scenario: A late version
- **WHEN** a version arrives whose time is older than the instance's newest time minus the horizon
- **THEN** it is not counted

### Requirement: The version cap
A window SHALL hold at most the newest versions of an instance up to the cap. Of versions with equal times, the later written SHALL be kept. A version older than every version of a full window SHALL not be counted. A version without any time SHALL fall out only by the cap, as the oldest.

#### Scenario: A cap of two
- **WHEN** a package is built with a cap of 2 and an attribute instance has three versions within the horizon
- **THEN** the aggregates count its two newest versions

#### Scenario: Equal times
- **WHEN** a window with a cap of 2 receives three versions with the same time
- **THEN** it keeps the two written last

### Requirement: The cap auto
The cap SHALL be `flink.aggregateVersions` of `helm/common.yaml`, `auto` by default. `auto` SHALL be the mini-batch size of the generated statementset divided by 10, rounded down, at least 1: 100 with the size of 1000. A positive integer, given there, by the build option for the cap or the make variable `AGGREGATE_VERSIONS`, SHALL override it; any other value SHALL stop the build.

#### Scenario: The default cap
- **WHEN** a package is built with the default helm values
- **THEN** its windows hold at most 100 versions per instance, and its statementset sets a mini-batch size of 1000

#### Scenario: An explicit cap
- **WHEN** a package is built with `AGGREGATE_VERSIONS=10`
- **THEN** its windows hold at most 10 versions per instance

#### Scenario: A wrong cap
- **WHEN** the cap is given as `0`, `-1`, `1.5` or `many`
- **THEN** the build stops with an error

### Requirement: The build warns about the cap
Once the build has written a window, it SHALL print a warning with the effective cap, the number of attributes read through a window, and for each horizon the interval, horizon divided by cap, below which an attribute that changes faster loses versions before the horizon ends. It SHALL name the settings of the cap and how `auto` is computed. A build without a window SHALL print no such warning.

#### Scenario: A package with aggregates
- **WHEN** a package whose aggregating rules read windows with the horizons `PT2H` and `PT24H` is built with the default cap
- **THEN** the build warns that at most the newest 100 versions count, that `PT2H` holds fully only for a change at most once per 1.2 min and `PT24H` once per 14.4 min, and names `flink.aggregateVersions`

#### Scenario: A package without aggregates
- **WHEN** a package without an aggregating SPARQL query is built
- **THEN** the build prints no warning about the cap

### Requirement: The write time stands in for observedAt
For a version without `observedAt`, its write time `ts` SHALL be its time, both for its place in the window and as the anchor. A version with `observedAt` SHALL be placed by its `observedAt`.

#### Scenario: Versions without observedAt
- **WHEN** an attribute instance has versions without `observedAt` written at 10:00, 10:30 and 11:05, read by a `COUNT(DISTINCT …)` with horizon `PT1H`
- **THEN** the count is that of the versions written at 10:30 and 11:05

#### Scenario: observedAt wins
- **WHEN** a version has both `observedAt` and `ts`
- **THEN** its place in the window and the anchor follow `observedAt`

### Requirement: The SQLite checks compute the same window
The SQLite checks of a package SHALL cut each window as Flink does: the same horizon per query, the same anchor, the same cap, the same order of equal times and the same fallback to `ts`, so that the SQL tests stay the oracle of Flink. Both methods SHALL write the same attributes for the same history.

#### Scenario: The SQL tests
- **WHEN** the SQL tests of aggregating rules with several horizons, deletions and versions without `observedAt` run with `classic` and with `ladder`
- **THEN** both write the expected attributes

#### Scenario: Flink and the oracle
- **WHEN** a history with versions falling out of the horizon, a late version, a deleted entity and its re-creation, and two horizons on one attribute is streamed into the Flink job
- **THEN** after each step Flink has written the attributes that the SQLite checks compute for the history so far

### Requirement: The window carries the attribute columns
A window SHALL carry every column of the attributes table that a query can read, all except the Kafka offset and the computed event time.

#### Scenario: The chart's table
- **WHEN** the columns of a window are compared with the attributes table of the sql-core chart
- **THEN** they are the table's columns without the offset and the event time

### Requirement: Queries without an aggregate are unchanged
A SPARQL rule or constraint without `GROUP BY`, whose rule node and node shape carry no `ifa:horizon` or a valid one, SHALL compile to the same SQL as before the horizon existed, in both methods. An invalid `ifa:horizon` stops the build for it as for any rule.

#### Scenario: A rule without GROUP BY
- **WHEN** a package whose SPARQL rules have no `GROUP BY` is compiled with `classic` and with `ladder`
- **THEN** its SQL contains no window and is the SQL compiled without this change

### Requirement: The state of aggregates over history is bounded
Under sustained updates of the attributes an aggregating query reads, the state of a window SHALL be bounded per attribute instance by its cap of versions, in both methods, whatever the horizon. A new version of an instance SHALL re-emit at most twice the cap of rows to each reader of its window: the old window withdrawn, the new one added.

#### Scenario: Sustained updates
- **WHEN** attributes read by aggregating rules get new versions continuously for ten minutes, spanning many horizons
- **THEN** the checkpointed state of the job stops growing once every instance holds its cap of versions, with `classic` and with `ladder`, while without the window it grows with every version

#### Scenario: Versions outside the horizon
- **WHEN** an attribute instance holds fewer than the cap of versions, some of them older than its horizon
- **THEN** they stay in the window's state until newer versions push them past the cap, but no aggregate counts them

#### Scenario: One update of a full window
- **WHEN** an attribute instance whose window holds the cap of versions gets a new version
- **THEN** each reader of the window receives at most twice the cap of rows for it, and with the cap `auto` the unchanged versions cancel within the mini-batch, so only a few rows reach the joins above
