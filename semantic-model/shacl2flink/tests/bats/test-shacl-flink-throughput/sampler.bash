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
# A sampler for load.bats: a line every few seconds while the load runs, in the
# background. bats waits for every process that holds its output (fd 3), so a
# sampler left running holds the whole job until its timeout (#1299). It ends by
# itself after its time, and stop_sampler, called from teardown, ends it on
# every path, a failed test included.

# start_sampler <seconds at most> <interval> <command...>: prints "# <tag> <time>
# <output of command>" to fd 3 every interval, for at most the given seconds
start_sampler() {
    local most=$1 every=$2
    shift 2
    (
        end=$(( SECONDS + most ))
        while [ "${SECONDS}" -lt "${end}" ]; do
            sleep "${every}"
            echo "# [${SAMPLER_TAG:-sampler}] $(date -u +%H:%M:%S) $("$@" 2>/dev/null || echo '?')" >&3
        done
    ) &
    echo $! > "${SAMPLER_PIDFILE:?}"
}

# stop_sampler: ends the sampler and what it runs, if it still runs
stop_sampler() {
    local pid
    [ -s "${SAMPLER_PIDFILE:?}" ] || return 0
    pid=$(cat "${SAMPLER_PIDFILE}")
    pkill -P "${pid}" 2>/dev/null || true
    kill "${pid}" 2>/dev/null || true
    rm -f "${SAMPLER_PIDFILE}"
}
