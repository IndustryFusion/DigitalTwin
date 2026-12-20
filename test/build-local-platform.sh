#!/bin/bash
# Copyright (c) 2022 Intel Corporation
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
. ../.env
. ../helm/env.sh


# Every build and push below ends the script when it fails, naming what failed: carrying on would let the
# platform install fail much later, on image pulls far from the cause. Removing an old Scorpio checkout may fail.
fail() {
    echo "Error: $*" >&2
    exit 1
}

echo Build the Scorpio application
( cd ../.. && rm -rf ScorpioBroker)

# Scorpio is built from one pinned commit of the IndustryFusion fork (branch scorpio-v6.0.2): the fork's patches
# on upstream 6.0.2.
SCORPIO_COMMIT=2e99ae379ea9ed8d551048d2a37e66c1bed05eb9
( cd ../.. && git clone https://github.com/IndustryFusion/ScorpioBroker.git ) || fail "cloning ScorpioBroker failed"
( cd ../../ScorpioBroker && git checkout -q "$SCORPIO_COMMIT" ) || fail "ScorpioBroker has no commit $SCORPIO_COMMIT"
# 6.0.2 needs JDK 21 and Maven 3.9: they come from a container, so the build needs Docker only.
# The Maven repository is the host's (~/.m2), with its settings.xml (a proxy) when there is one.
mkdir -p "$HOME/.m2"
MVN_SETTINGS=()
[ -f "$HOME/.m2/settings.xml" ] && MVN_SETTINGS=(-s /m2/settings.xml)
( cd ../../ScorpioBroker && docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -e MAVEN_CONFIG=/tmp/.m2 -v "$PWD:/src" -v "$HOME/.m2:/m2" -w /src \
    maven:3.9-eclipse-temurin-21 mvn -B -Duser.name=scorpio -Dmaven.repo.local=/m2/repository "${MVN_SETTINGS[@]}" clean package -DskipTests \
    -Dkafka -Pkafka -Dquarkus.profile=kafka -pl AllInOneRunner -am ) || fail "the Maven build of Scorpio failed"
# One bake builds every image, with its license files, labels, SBOM and provenance, and pushes it to the
# cluster's registry, which the builder reaches as localhost (#1527). Nothing goes into the local docker store.
builder=${BUILDX_BUILDER:-$(bash ./platform-builder.sh)} || fail "no BuildKit builder for the images"
licenses=$(mktemp -d)
bakefile=$(mktemp)
trap 'rm -rf "$licenses" "$bakefile"' EXIT
DOCKER_TAG="$DOCKER_TAG" LOCAL_REGISTRY="localhost:${LOCAL_REGISTRY##*:}" python3 ./platform-bake.py --licenses "$licenses" --scorpio ../../ScorpioBroker \
    > "$bakefile" || fail "the bake file of the images could not be written"
echo Build the images and push them to the local registry
# A newer buildx reads a context outside the working directory only when allowed: the repository, Scorpio's
# checkout and the license files. An older one (the private runner has 0.10) knows no --allow and reads them.
allow=()
if docker buildx bake --help 2> /dev/null | grep -q -- '--allow'; then
    allow=(--allow "fs.read=$(cd .. && pwd)" --allow "fs.read=$(cd ../../ScorpioBroker && pwd)" --allow "fs.read=$licenses")
fi
docker buildx bake --builder "$builder" -f "$bakefile" ${allow[@]+"${allow[@]}"} \
    || fail "the build of the images failed (the failing image is named above)"
