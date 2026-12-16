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
# The time limits of notifications reach the broker as the chart's values say
# (#1483, helm/charts/scorpio/README.md "Time limits of notifications").

CHART="${BATS_TEST_DIRNAME}/../../helm/charts/scorpio"

setup_file() {
    sed -n '/<<.EOF.$/,/^EOF$/p' "${BATS_TEST_DIRNAME}/scorpio-egress-policy.bats" | sed '1d;$d' > "${BATS_FILE_TMPDIR}/platform.yaml"
    grep -q '^clusterSvcName:' "${BATS_FILE_TMPDIR}/platform.yaml"
}

# limits [helm args]: the broker's notification settings, "<name>=<value>" per line
limits() {
    helm template scorpio "${CHART}" -f "${BATS_FILE_TMPDIR}/platform.yaml" --show-only templates/scorpio-aaio.yaml "$@" \
        | yq '.spec.template.spec.containers[0].env[] | select(.name == "SCORPIO_NOTIFICATION*") | .name + "=" + .value'
}

@test "the limits are values, passed to the broker" {
    run limits --set notification_vars.SCORPIO_NOTIFICATION_TIMEOUT=8s --set notification_vars.SCORPIO_NOTIFICATION_LONGEST_PAUSE=0s
    [ "$status" -eq 0 ]
    [ "$(sort <<<"${output}" | xargs)" = "SCORPIO_NOTIFICATION_LONGEST_PAUSE=0s SCORPIO_NOTIFICATION_TIMEOUT=8s" ]
}

@test "without values the broker uses its own defaults" {
    run limits
    [ "$status" -eq 0 ]
    [ -z "${output}" ]
}
