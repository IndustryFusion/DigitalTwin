# Tasks

- [x] 1. The broker's fork limits notifications and pauses endpoints, with settings. Verified by the fork's unit tests (`NotificationLimitsTest`, `MqttNotificationTest`), which cover one slow answer, the pause and its end.
- [x] 2. `test/build-local-platform.sh` builds that commit. Verified by the K8s tests.
- [x] 3. The contract test covers *Time limits of notification connections*. Verified by `test/context-broker/run.sh`: it passes with the new commit and fails with the one before.
- [x] 4. The chart passes the settings on (`notification_vars`), and its README describes them. Verified by a render test.
