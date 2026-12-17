#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# What a restart loop is (gh-1405) reaches both who judge it, the platform
# watchdog and the Kafka Connect restarter, from the same values.

CHARTS="${BATS_TEST_DIRNAME}/../../helm/charts"

# loop_env <chart> <template>: the settings in the CronJob's container. Only
# that template is rendered: the charts' others need the platform's values.
loop_env() {
    local chart="${BATS_TEST_TMPDIR}/$1"
    mkdir -p "${chart}/templates"
    cp "${CHARTS}/$1/Chart.yaml" "${chart}/"
    cp "${CHARTS}/$1/templates/$2" "${chart}/templates/"
    helm template x "${chart}" --set alerta.internalPort=80,flink.ttl=1 \
        --set watchdog.restartLoop.failovers=5,watchdog.restartLoop.window=20m \
        | yq 'select(.kind == "CronJob") | .spec.jobTemplate.spec.template.spec.containers[0].env[] | select(.name == "RESTART_LOOP*") | .name + "=" + .value' \
        | sort | xargs
}

@test "the watchdog and the restarter get the same definition of a restart loop from the values" {
    expected="RESTART_LOOP_FAILOVERS=5 RESTART_LOOP_WINDOW=20m"
    [ "$(loop_env alerta platform-watchdog.yaml)" = "${expected}" ]
    [ "$(loop_env kafka connect-restarter.yaml)" = "${expected}" ]
}
