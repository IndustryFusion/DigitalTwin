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
# The JSON-LD context server of the owl2instances tests, sourced by test.bash.
#
# Every run starts its own server on a free port and stops only that server, by
# its PID: two runs at the same time (two checkouts, CI and a local run) don't
# share a port and don't stop each other's server (gh-1327).
#
# After start_context_server, LOCAL_CONTEXT is the URL of this run's context.
# The expected *.instances files name EXPECTED_CONTEXT instead;
# expected_with_local_context writes a copy that names this run's.

CONTEXT_SERVER_DIR=${CONTEXT_SERVER_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}
CONTEXT_SERVER_SCRIPT=${CONTEXT_SERVER_DIR}/serve_context.py
CONTEXT_FILE=${CONTEXT_FILE:-context.jsonld}
EXPECTED_CONTEXT=http://localhost:8099/${CONTEXT_FILE}
CONTEXT_SERVER_PID=
CONTEXT_SERVER_PORT=
LOCAL_CONTEXT=

# start_context_server <file>: serves <file> on a free port and sets LOCAL_CONTEXT.
start_context_server() {
    local file=$1 port_file attempt
    stop_context_server
    port_file=$(mktemp)
    rm -f "${port_file}"
    python3 "${CONTEXT_SERVER_SCRIPT}" -p 0 --port-file "${port_file}" "${file}" &
    CONTEXT_SERVER_PID=$!
    for attempt in $(seq 100); do
        if [ -s "${port_file}" ]; then
            break
        fi
        if ! kill -0 "${CONTEXT_SERVER_PID}" 2>/dev/null; then
            echo "The context server ended before it listened (attempt ${attempt})" >&2
            CONTEXT_SERVER_PID=
            return 1
        fi
        sleep 0.1
    done
    if [ ! -s "${port_file}" ]; then
        echo "The context server did not listen within 10 s" >&2
        rm -f "${port_file}"
        stop_context_server
        return 1
    fi
    CONTEXT_SERVER_PORT=$(cat "${port_file}")
    rm -f "${port_file}"
    LOCAL_CONTEXT=http://localhost:${CONTEXT_SERVER_PORT}/${CONTEXT_FILE}
}

# stop_context_server: stops the server this run started, and no other.
stop_context_server() {
    if [ -n "${CONTEXT_SERVER_PID}" ]; then
        kill "${CONTEXT_SERVER_PID}" 2>/dev/null || echo "Server not running anyway"
        wait "${CONTEXT_SERVER_PID}" 2>/dev/null || true
    fi
    CONTEXT_SERVER_PID=
    CONTEXT_SERVER_PORT=
}

# expected_with_local_context <expected> <copy>: <expected> with EXPECTED_CONTEXT replaced by LOCAL_CONTEXT.
expected_with_local_context() {
    sed "s#${EXPECTED_CONTEXT}#${LOCAL_CONTEXT}#g" "$1" > "$2"
}
