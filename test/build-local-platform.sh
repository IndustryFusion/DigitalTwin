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

# The images of docker-compose.yml that are not there (after a failed build).
missing_images() {
    (cd .. && DOCKER_PREFIX=${LOCAL_REGISTRY}/ibn40 docker-compose config --images) | while read -r image; do
        docker image inspect "$image" > /dev/null 2>&1 || echo "$image"
    done
}

echo Build DT containers and push to local registry
if ! (cd .. && DOCKER_PREFIX=${LOCAL_REGISTRY}/ibn40 docker-compose build); then
    fail "docker-compose build failed; images not built: $(missing_images | tr '\n' ' ')"
fi
DOCKER_PREFIX=${LOCAL_REGISTRY}/ibn40 bash ./finish-image.sh --compose \
    || fail "adding /licenses and the labels to the images failed (the failing image is named above)"
(cd .. && DOCKER_PREFIX=${LOCAL_REGISTRY}/ibn40 docker-compose push) \
    || fail "docker-compose push of the ${LOCAL_REGISTRY}/ibn40 images failed (the failing image is named above)"

echo Build Scorpio containers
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
# The fork's Dockerfile.jvm, with the base's packages brought to the current release (#1527)
SCORPIO_DOCKERFILE="$(cd .. && pwd)/images/scorpio-all-in-one-runner.Dockerfile"
( cd ../../ScorpioBroker && docker build -f "$SCORPIO_DOCKERFILE" \
    -t "ibn40/scorpio-all-in-one-runner:$DOCKER_TAG" AllInOneRunner ) \
    || fail "docker build of ibn40/scorpio-all-in-one-runner:$DOCKER_TAG failed"
bash ./finish-image.sh "ibn40/scorpio-all-in-one-runner:$DOCKER_TAG" \
    "$SCORPIO_DOCKERFILE" ../../ScorpioBroker \
    https://github.com/IndustryFusion/ScorpioBroker BSD-3-Clause \
    || fail "adding /licenses and the labels to ibn40/scorpio-all-in-one-runner:$DOCKER_TAG failed"

# Tag the Scorpio images for the local registry and push them. The list comes in by process substitution, not
# a pipe, so that fail ends the script, not a subshell.
pushed=0
while read -r image; do
    # The image path from 'ibn40/' on; this handles both 'ibn40/...' and 'scorpiobroker/ibn40/...'
    image_path=$(echo "$image" | sed -n 's|.*\(ibn40/.*\)|\1|p')
    if [ -z "$image_path" ]; then
        echo "Skipping image '$image' as it does not match expected patterns."
        continue
    fi
    new_image="${LOCAL_REGISTRY}/${image_path}"
    echo "Tagging and pushing: $image -> $new_image"
    docker tag "$image" "$new_image" || fail "docker tag $image $new_image failed"
    docker push "$new_image" || fail "docker push $new_image failed"
    echo "Successfully tagged and pushed: $new_image"
    pushed=$((pushed + 1))
done < <(docker images --format "{{.Repository}}:{{.Tag}}" | grep scorpio | grep ibn40 | grep "${DOCKER_TAG}" \
    | grep -v "${LOCAL_REGISTRY}")
[ "$pushed" -gt 0 ] || fail "no ibn40 Scorpio image tagged ${DOCKER_TAG} to push"
