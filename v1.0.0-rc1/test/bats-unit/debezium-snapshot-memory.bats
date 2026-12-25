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
# The negative control of test/debezium-snapshot-memory (#1268): the connector
# defaults reproduce the problem when they run out of the heap, whether the JVM
# throws in time or is still collecting garbage at the limit when the time runs out.

ROOT="${BATS_TEST_DIRNAME}/../.."
bats_require_minimum_version 1.5.0

setup() {
    # shellcheck source=/dev/null
    . "${ROOT}/test/debezium-snapshot-memory/verdict.bash"
}

@test "the heap of the chart reads as MB, in every unit -Xmx takes" {
    [ "$(heap_mb 128M)" = 128 ]
    [ "$(heap_mb 128m)" = 128 ]
    [ "$(heap_mb 1g)" = 1024 ]
    [ "$(heap_mb 131072k)" = 128 ]
    [ "$(heap_mb 134217728)" = 128 ]
}

@test "an OutOfMemoryError reproduces the problem" {
    run defaults_reproduce OOM 127 50000 219500 128
    [ "$status" -eq 0 ]
    [[ "$output" == *OutOfMemoryError* ]]
}

@test "the run of #1268 reproduces it: the time ran out with the live heap at 125 of 128 MB and 61331 records" {
    run defaults_reproduce timeout 125 61331 219500 128
    [ "$status" -eq 0 ]
    [[ "$output" == *"125 of 128 MB"* ]]
}

@test "a timeout with room left in the heap does not reproduce it" {
    run defaults_reproduce timeout 100 61331 219500 128
    [ "$status" -eq 1 ]
}

@test "a timeout after every record arrived does not reproduce it, even with a full heap" {
    run defaults_reproduce timeout 127 219500 219500 128
    [ "$status" -eq 1 ]
}

@test "a completed snapshot or a failed task does not reproduce it" {
    run defaults_reproduce COMPLETED 120 219500 219500 128
    [ "$status" -eq 1 ]
    run defaults_reproduce TASK-FAILED 127 1000 219500 128
    [ "$status" -eq 1 ]
}

# the patterns are the script's own text, $ included
# shellcheck disable=SC2016
@test "test.sh judges the defaults with defaults_reproduce and the chart's heap" {
    grep -q '\. "$HERE/verdict.bash"' "${ROOT}/test/debezium-snapshot-memory/test.sh"
    grep -q 'defaults_reproduce "$R" "$P" "$N" "$ROWS" "$(heap_mb "$HEAP")"' "${ROOT}/test/debezium-snapshot-memory/test.sh"
    run ! grep -q '\[ "$R" = OOM \] ||' "${ROOT}/test/debezium-snapshot-memory/test.sh"
}
