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
# `make build` on a KMS package with components (contracts/kms-package): a
# package built on kms/example, which replaces one of its constraints and adds
# a rule of its own, is assembled and compiled, and the SQL says both.
# Needs the SemForge SDK (make setup). Run from semantic-model/shacl2flink.

set -euo pipefail
SEMFORGE=${SEMFORGE:-semforge}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
plant="$work/plant"

$SEMFORGE component add ../kms/example --to "$plant"
cat > "$plant/shacl.ttl" <<'EOF'
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ngsild: <https://uri.etsi.org/ngsi-ld/> .
@prefix iffBaseEntities: <https://industryfusion.github.io/contexts/example/v0/base_entities/> .
@prefix plant: <https://example.org/plant/shapes/> .

plant:FilterStrengthFloor a sh:NodeShape ;
    sh:targetClass iffBaseEntities:Filter ;
    sh:property [ sh:path iffBaseEntities:hasStrength ;
        sh:property [ sh:path ngsild:hasValue ; sh:minInclusive 7.5 ] ] .
EOF
$SEMFORGE override iffBaseShacl:FilterShape --path iffBaseEntities:hasStrength \
    --constraint sh:maxInclusive --value 123 --in "$plant"

make build KMS="$plant" SEMFORGE="$SEMFORGE"

# The component's maximum is the override's, and the package's own rule is in.
grep -q '123\.0' output/shacl-constraints-maps.yaml \
    || { echo "the override (123.0) is not in the compiled constraints"; exit 1; }
grep -q '7\.5' output/shacl-constraints-maps.yaml \
    || { echo "the package's own rule (7.5) is not in the compiled constraints"; exit 1; }
# Assembled with the context inline: nothing has to be served for it.
assembled=$(bash ./assemble_kms.sh "$plant" "$SEMFORGE")
python3 - "$assembled/model-instance.jsonld" <<'EOF'
import json, sys
entities = json.load(open(sys.argv[1]))
assert entities and all(not isinstance(e['@context'], str) for e in entities), \
    'the assembled entities do not carry the context inline'
EOF
# shacl-resync refuses a KMS on the command line: also when the Makefile has
# replaced it by the assembled form.
origin=$(make -s --eval 'show-kms-origin: ; @echo $(KMS_ORIGIN)' show-kms-origin \
    KMS="$plant" SEMFORGE="$SEMFORGE")
[ "$origin" = "command line" ] \
    || { echo "KMS_ORIGIN is '$origin' for a package with components on the command line"; exit 1; }
echo "a package with components builds from its assembled form"
