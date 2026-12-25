#!/usr/bin/env bash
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
# Run by bats once before the suites of this directory: no test may reach a
# Kubernetes cluster, whatever the machine's kubectl context is.
#
# A suite puts its own kubectl stand-in first in PATH. Without one, or after
# its teardown has deleted it while a script it started still runs (a time
# limit that ends bats: the script's SIGTERM handler then marks a failed
# resync), the next kubectl in PATH is the guard here. It refuses, says what
# was asked, and notes it in ${UNIT_TEST_GUARD}/calls. helm may render and
# package, nothing that talks to a cluster. KUBECONFIG points to an empty
# file, so that what doesn't go through PATH finds no cluster either.
#
# The directory stays after the run, as a script may outlive it.

setup_suite() {
    UNIT_TEST_GUARD="${TMPDIR:-/tmp}/bats-unit-guard-$(id -u)"
    mkdir -p "${UNIT_TEST_GUARD}/bin"
    # its owner's only, or helm warns about it in the middle of what it renders
    ( umask 077; : > "${UNIT_TEST_GUARD}/kubeconfig" )
    chmod 600 "${UNIT_TEST_GUARD}/kubeconfig"
    cat > "${UNIT_TEST_GUARD}/bin/kubectl" <<'GUARD'
#!/usr/bin/env bash
echo "$(date -u +%FT%TZ) kubectl $*" >> "$(dirname "$0")/../calls"
echo "refused: a unit test may not reach a cluster (kubectl $*); give the suite a kubectl stand-in" >&2
exit 97
GUARD
    cat > "${UNIT_TEST_GUARD}/bin/helm" <<'GUARD'
#!/usr/bin/env bash
guard=$(cd "$(dirname "$0")" && pwd)
case "${1:-}" in
    template|lint|dependency|dep|version|show|inspect|package|create|repo|search|env|plugin|verify|completion|help|--help|-h|"")
        real=$(PATH=$(tr ':' '\n' <<<"$PATH" | grep -vxF "$guard" | paste -sd: -) command -v helm) \
            || { echo "no helm installed" >&2; exit 127; }
        exec "$real" "$@" ;;
esac
echo "$(date -u +%FT%TZ) helm $*" >> "${guard}/../calls"
echo "refused: a unit test may not reach a cluster (helm $*)" >&2
exit 97
GUARD
    chmod +x "${UNIT_TEST_GUARD}/bin/kubectl" "${UNIT_TEST_GUARD}/bin/helm"
    export UNIT_TEST_GUARD KUBECONFIG="${UNIT_TEST_GUARD}/kubeconfig"
    export PATH="${UNIT_TEST_GUARD}/bin:${PATH}"
}
