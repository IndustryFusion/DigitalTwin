#!/usr/bin/env bash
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
# free-disk.sh: exit 1 when less than MIN_FREE_GB are free where Docker keeps
# its data or in the current directory (#1610). The full K8s tests need the
# room for every image twice, in Docker and in the cluster; without it the
# pods of the platform are evicted half an hour later. It deletes nothing.
set -euo pipefail
MIN_FREE_GB="${MIN_FREE_GB:-30}"

docker_root=$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)
status=0
for path in "${docker_root:-/var/lib/docker}" "$PWD"; do
    [ -e "$path" ] || continue      # no Docker yet: the workspace decides
    free_kb=$(df -Pk "$path" | awk 'NR == 2 { print $4 }')
    if ! [[ "$free_kb" =~ ^[0-9]+$ ]]; then
        echo "::error::the free disk space of ${path} cannot be read"
        exit 1
    fi
    free_gb=$(( free_kb / 1024 / 1024 ))
    if [ "$free_gb" -lt "$MIN_FREE_GB" ]; then
        echo "::error::only ${free_gb} GB free on the runner, need ${MIN_FREE_GB} (${path})"
        status=1
    else
        echo "${free_gb} GB free at ${path}, need ${MIN_FREE_GB}"
    fi
done
exit "$status"
