#!/bin/bash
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
# Moves the images build-local-platform.sh built from one runner to others:
# the K8s e2e builds them once and every shard loads them. The images are
# indexes with their SBOM and provenance; skopeo copies them whole, as an OCI
# layout, so that the shards run what the nightly publishes (#1527).
#
#   platform-images.sh save <file>  the local registry's ibn40 images -> zstd archive
#   platform-images.sh load <file>  archive -> local registry
set -euo pipefail

cd "$(dirname "$0")"
# shellcheck disable=SC1091
. ../.env
# shellcheck disable=SC1091
. ../helm/env.sh

# the cluster's registry, as seen from the host
REGISTRY="localhost:${LOCAL_REGISTRY##*:}"

# Every image the install needs, as ibn40/<name>:<tag>: the services of
# docker-compose.yml and Scorpio's all-in-one runner.
expected() {
    DOCKER_PREFIX=ibn40 DOCKER_TAG="${DOCKER_TAG}" docker compose -f ../docker-compose.yml config --images
    echo "ibn40/scorpio-all-in-one-runner:${DOCKER_TAG}"
}

case "${1:-}" in
    save)
        layout=$(mktemp -d)
        while read -r image; do
            skopeo copy -q --all --src-tls-verify=false "docker://${REGISTRY}/${image}" "oci:${layout}:${image}" \
                || { echo "missing image: ${REGISTRY}/${image}" >&2; exit 1; }
            echo "saved ${image}"
        done < <(expected)
        tar -C "${layout}" -cf - . | zstd -q -T0 -3 -o "${2:?file missing}"
        rm -rf "${layout}"
        ls -lh "$2"
        ;;
    load)
        layout=$(mktemp -d)
        zstd -q -dc "${2:?file missing}" | tar -C "${layout}" -xf -
        count=0
        while read -r image; do
            skopeo copy -q --all --dest-tls-verify=false "oci:${layout}:${image}" "docker://${REGISTRY}/${image}"
            count=$((count + 1))
        done < <(jq -r '.manifests[].annotations["org.opencontainers.image.ref.name"]' "${layout}/index.json")
        rm -rf "${layout}"
        echo "pushed ${count} images to ${REGISTRY}"
        ;;
    *) echo "usage: $0 save|load <file>" >&2; exit 2 ;;
esac
