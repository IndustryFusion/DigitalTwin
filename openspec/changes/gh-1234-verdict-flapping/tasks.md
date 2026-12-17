# Tasks

Core Services' unit tests run in `Build` with its image; bats unit tests in the job `test-scripts`; the K8s shards `flink`, `flink-deploy`, `broker` and `flink-throughput` run the end-to-end suites. New tests are written first and fail on `main`.

## 1. Tests first

- [x] 1.1 Unit tests of the wait, with a test harness that controls the clock: every scenario of "An alert is forwarded once it has settled" and "The limits are values of the chart". Verified: they fail against today's window and filter where the scenario differs.
- [x] 1.2 The recorded topic `iff.alerts.bulk` of a steady run as a test resource, reduced to the alerts that flapped and some that did not, replayed with its times: the right states are forwarded, and nothing false. Verified: with a gap of 200 ms the same test finds the false records.
- [x] 1.3 Start behaviour: the reader starts at the look-back time, and an old raise that was cleared is not forwarded ("A restart loses no waiting alert"). Verified by a unit test of the start offset and one of the replay.
- [x] 1.4 bats unit tests of the judgement used by tests 6 and 24, with recorded sequences: accepted pairs, a changed text, an alert that stays cleared, one that stays raised, a missing record. Verified in `test-scripts`.
- [x] 1.5 `test/bats-unit/shacl-resync.bats`: the reset empties `iff.alerts.bulk` before the restart; a quiet period not longer than the maximum wait is refused before the first step. Verified: both fail on `main`.

- [x] 1.6 Tests of the generated SQL: both places sort the members' texts, with both dialects; an alert with two violated members has the same text whatever the order of arrival, in SQLite and in a run in Flink (`tests/flink_plan`). Verified: they fail on `main`.

## 2. Core Services

- [x] 2.1 The wait of D1 and D2 in place of the window and the filter, with the timeout added after it as today. Verified by 1.1 and 1.2.
- [x] 2.2 The look-back start of D4. Verified by 1.3.
- [x] 2.3 The log line after the look-back: alerts read again, alerts forwarded. Verified by a unit test of the counts.
- [x] 2.4 Both limits from the environment, checked at the start. Verified by 1.1.

## 3. Chart, resync, tests

- [x] 3.1 `helm/values.yaml.gotmpl` and the Flink deployment pass both limits, the look-back time and the buffer timeout, and the retention of `iff.alerts.bulk` is the look-back time plus 5 minutes. Verified by a render test in `test/bats-unit`; `kafka-topic-segments.bats` still passes.
- [x] 3.7 The warning of a quiet time below four times the latency, in both helmfiles, and its documentation. Verified by a bats unit test: named below, silent at the defaults, exit status 0 in both.
- [x] 3.2 `shacl_resync.sh`: the reset empties the topic, the quiet period is checked. Verified by 1.5 and the resync suite in the K8s shard.
- [ ] 3.3 Test 6 of `test-shacl-flink-deploy.bats` and test 24 of `test-shacl-flink-e2e.bats` use the judgement and print the records on failure. Verified by 1.4 and the K8s shards.
- [x] 3.4 `test-alerta-bulk-filter.bats` with steps longer than the quiet time, and a pair within it that is not forwarded. Verified by its K8s shard.

- [x] 3.5 `lib/shacl_properties_to_sql.py`: the sorted texts of D7. Verified by 1.6, `make test-kms` and the plan check; the generated files differ from `main` only in these texts and the latency.
- [x] 3.6 The latency as a value of the chart, 100 ms by default, through the generated statementset. Verified by a unit test of the generator and a render test with another value.

## 4. Proof and documentation

- [x] 4.1 One run of the real statement set with Core Services and the alerta-bridge in local containers, against a stand-in for Alerta that records every post: steady load, bursts, and a backlog of several thousand records in `iff.alerts.bulk` that takes longer than the quiet time to read, before and after the change. Verified by the numbers in the Pull Request: false posts before, none within the quiet time after.
- [x] 4.2 A restart of Core Services inside the wait, and an outage of some minutes, in the same setup. Verified: the raises are posted; the number of repeated posts is in the Pull Request.
- [x] 4.3 The chosen values measured again with the same load, and the time of an alert per rule type. Verified by the numbers in the Pull Request.
- [x] 4.4 The shard `flink-throughput` passes with 100 ms and no buffer timeout: 400 records/s read and caught up as specified. Verified by its K8s run.
- [x] 4.5 The documentation of the alert path names the values, how the latency and the quiet time belong together, the CPU and what remains; the text for the release notes is in the Pull Request. Verified by review.
