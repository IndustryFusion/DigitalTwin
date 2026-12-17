#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

load "lib/utils"
load "lib/linter"

@test "linting tests" {

	run lint "test-horizontal-platform/horizontal-platform-up-and-running-first.bats"
	[ "$status" -eq 0 ]

	run lint "test-horizontal-platform/horizontal-platform-up-and-running-second.bats"
	[ "$status" -eq 0 ]

	run lint "test-horizontal-platform/horizontal-platform-up-and-running-third.bats"
	[ "$status" -eq 0 ]
	
	run lint "test-horizontal-platform/horizontal-platform-up-and-running-velero.bats"
	[ "$status" -eq 0 ]

	run lint "test-operators/operators-are-up.bats"
	[ "$status" -eq 0 ]

	run lint "test-operators/operators-are-up-cert-manager.bats"
	[ "$status" -eq 0 ]

	run lint "test-jobs/keycloak-realm-import-job-is-up.bats"
	[ "$status" -eq 0 ]

	run lint "test-bridges/test-alerta-bridge.bats"
	[ "$status" -eq 0 ]

	run lint "test-bridges/test-debezium-bridge.bats"
	[ "$status" -eq 0 ]

	run lint "test-bridges/test-ngsild-updates-bridge.bats"
	[ "$status" -eq 0 ]

	run lint "test-bridges/test-bridge-health.bats"
	[ "$status" -eq 0 ]

	run lint -x -P test-outages test-outages/outage.bash ./*/*.bats
	[ "$status" -eq 0 ]
}