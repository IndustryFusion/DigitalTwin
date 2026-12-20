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
# platform-builder.sh: prints the name of the BuildKit builder the platform's
# images are built with, and creates it when it isn't there (#1527). A
# docker-container builder writes SBOM and provenance, which the docker
# driver can't. With the host's network it reaches the cluster's registry on
# localhost; the host's proxy settings are passed on.
set -euo pipefail

name=${PLATFORM_BUILDER:-iff-platform}
# The version in the log: the bake needs one that knows --allow.
echo "platform-builder: $(docker buildx version)" >&2
if ! docker buildx inspect "${name}" > /dev/null 2>&1; then
    options=(--driver-opt network=host)
    for var in HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy; do
        [ -z "${!var:-}" ] || options+=(--driver-opt "env.${var}=${!var}")
    done
    docker buildx create --name "${name}" --driver docker-container "${options[@]}" > /dev/null
fi
docker buildx inspect --bootstrap "${name}" > /dev/null
echo "${name}"
