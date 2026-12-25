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
# A prepared build (openspec gh-1328-kms-deployer, design 15): what a deploy
# of the validation reads, built once when the package is uploaded.
#
#   prepared.sh save <dir> <output dir> <chart dir> <shapes> <knowledge>
#   prepared.sh restore <dir> <output dir> <chart dir>
#
# <dir> holds output/ (the tables' SQL and the Kafka objects, without the
# SQLite files), chart/ (the rendered shacl chart) and merged/ (the shapes and
# the knowledge Fuseki gets).

set -euo pipefail

usage() {
    echo "usage: $0 save <dir> <output> <chart> <shapes> <knowledge> | restore <dir> <output> <chart>" >&2
    exit 2
}

case "${1:-}" in
save)
    [ "$#" -eq 6 ] || usage
    dir=$2
    rm -rf "$dir"
    mkdir -p "$dir/merged"
    cp -rp "$3" "$dir/output"
    find "$dir/output" \( -name '*.sqlite' -o -name '*.db' \) -delete
    cp -rp "$4" "$dir/chart"
    cp -p "$5" "$dir/merged/shacl.ttl"
    cp -p "$6" "$dir/merged/knowledge.ttl"
    ;;
restore)
    [ "$#" -eq 4 ] || usage
    dir=$2
    for part in output chart merged/shacl.ttl merged/knowledge.ttl; do
        [ -e "$dir/$part" ] || { echo "the prepared build $dir has no $part" >&2; exit 1; }
    done
    rm -rf "$3" "$4"
    cp -rp "$dir/output" "$3"
    mkdir -p "$(dirname "$4")"
    cp -rp "$dir/chart" "$4"
    ;;
*)
    usage
    ;;
esac
