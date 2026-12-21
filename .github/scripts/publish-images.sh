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
# publish-images.sh <tag>...: copies every platform image from the cluster's
# registry to Docker Hub, under each <tag>, and prints what it published
# (#1527). crane copies the whole index, with SBOM and provenance, so the
# published image is the tested one, digest for digest; a tag and push of the
# local docker store would drop both. It checks the digest after each copy.
# publish-images.sh --list prints the images in the cluster's registry instead.
#
# DOCKER_PREFIX (default ibn40) is the namespace, PUBLISH_REGISTRY (default
# docker.io) the registry. crane reaches registries on localhost over plain
# HTTP by itself, the cluster's and the trial's throwaway one; every other
# target is reached with TLS only, never with --insecure, which would allow a
# fallback that sends the push credentials unencrypted. crane uses the
# credentials of docker login. Needs crane, and the platform's .env.
set -euo pipefail

[ "$#" -gt 0 ] || { echo "usage: $0 <tag>..." >&2; exit 2; }
root="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck disable=SC1091
. "${root}/.env"
# shellcheck disable=SC1091
. "${root}/helm/env.sh"
source_registry="localhost:${LOCAL_REGISTRY##*:}"
target="${PUBLISH_REGISTRY:-docker.io}"
prefix="${target}/${DOCKER_PREFIX:-ibn40}"
# the trial's throwaway registry on this machine only
plain=()
case "${target}" in localhost:*|127.0.0.1:*) plain=(--insecure) ;; esac

images() {
    (cd "${root}" && DOCKER_PREFIX=x DOCKER_TAG=x docker compose config --images) | sed 's#^x/##; s#:x$##'
    echo scorpio-all-in-one-runner
}

if [ "$1" = --list ]; then
    images | sed "s#.*#${source_registry}/ibn40/&:${DOCKER_TAG}#"
    exit 0
fi

published=()
while read -r name; do
    from="${source_registry}/ibn40/${name}:${DOCKER_TAG}"
    digest="$(crane digest "${from}")" || { echo "error: ${from} is not in the local registry" >&2; exit 1; }
    for tag in "$@"; do
        to="${prefix}/${name}:${tag}"
        crane copy "${plain[@]}" "${from}" "${to}" > /dev/null
        [ "$(crane digest "${plain[@]}" "${to}")" = "${digest}" ] || { echo "error: ${to} has another digest than ${from}" >&2; exit 1; }
        echo "published ${to}@${digest}" >&2
        published+=("${to}")
    done
done < <(images)
echo "${published[*]}"
