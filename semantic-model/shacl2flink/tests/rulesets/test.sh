#!/bin/bash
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
# The core rule set in a generated OPC UA package, through shacl2flink and
# SQLite (openspec gh-1300-opcua-rulesets, opcua/kms-packaging):
#
#   tests/rulesets/test.sh <generated package>
#
# The package is the pump example built by owl2kms.py from
# semantic-model/opcua/tests/owl2instances/test_pumps_eurange.xml, whose
# MotorTemperature has the EURange 0.0 to 400.0 and the value 401.0
# (`make kms-eurange-package` in semantic-model/opcua).
#
# - "Alert in the package": a package with the generated one as its component
#   raises the alert of the rule EURange for the entity, with the text naming
#   the attribute and the range.
# - "EURange switched off": the same with an override deactivating the rule's
#   shape raises no EURange alert, and every other alert is unchanged.
#
# Both build from the assembled form (make build on a package with
# components), whose entities carry the package's context inline, so nothing
# is fetched. Needs the SemForge SDK. Run from semantic-model/shacl2flink.

set -euo pipefail
SEMFORGE=${SEMFORGE:-semforge}
# The sqlite3 to run: the Build passes the system one, as the conda environment brings a much slower one.
SQLITE3=${SQLITE3:-sqlite3}
[ $# -eq 1 ] || { echo "usage: $0 <generated package>" >&2; exit 2; }
package=$(cd "$1" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
RULE=SPARQLConstraintComponent\(EURange\)
TEXT='http://opcfoundation.org/UA/Pumps/hasMotorTemperature not in [0.0, 400.0]'

# What a phase took, on stderr: the CI log says where the time goes.
phase() {
    echo "# $(date -u +%H:%M:%S) $*" >&2
}

# The alerts of a package: resource, event, severity, text -- one per line.
alerts() {
    local start=$SECONDS
    make build KMS="$1" SEMFORGE="$SEMFORGE" >&2
    phase "built $(basename "$1") in $((SECONDS - start)) s:" \
        "$(cd output && wc -c ./*.sqlite | tr '\n' ' ')"
    local db=output/database.db
    rm -f "$db"
    for table in rdf core ngsild ngsild-models shacl-validation; do
        start=$SECONDS
        # A throwaway database: one transaction, no journal, no sync.
        { echo 'PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; BEGIN;'
          cat "output/$table.sqlite"
          echo 'COMMIT;'; } | "$SQLITE3" "$db" > /dev/null
        phase "loaded $table.sqlite in $((SECONDS - start)) s"
    done
    start=$SECONDS
    echo "select resource, event, severity, text from alerts_bulk_view where severity <> 'ok';" \
        | "$SQLITE3" -quote -noheader "$db" | LC_ALL=C sort
    phase "read the alerts in $((SECONDS - start)) s"
}

phase "sqlite3 is $(command -v "$SQLITE3"), $("$SQLITE3" --version | cut -d' ' -f1)"
for consumer in with without; do
    $SEMFORGE component add "$package" --to "$work/$consumer" >&2
done
$SEMFORGE override uarules:EURange --deactivate --in "$work/without" >&2

alerts "$work/with" > "$work/with.alerts"
alerts "$work/without" > "$work/without.alerts"

grep -F "'$RULE','warning'" "$work/with.alerts" | grep -qF "$TEXT" \
    || { echo "no EURange alert naming '$TEXT' in the package:"; cat "$work/with.alerts"; exit 1; }
if grep -qF "'$RULE'" "$work/without.alerts"; then
    echo "the EURange alert is raised although the rule is switched off:"
    cat "$work/without.alerts"
    exit 1
fi
grep -vF "'$RULE'" "$work/with.alerts" > "$work/others.alerts" || true
diff "$work/others.alerts" "$work/without.alerts" \
    || { echo "switching EURange off changed other alerts"; exit 1; }
echo "the EURange rule alerts in the generated package, and an override switches it off alone"
