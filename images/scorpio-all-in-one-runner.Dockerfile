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
# Scorpio's runtime image: the fork's AllInOneRunner/src/main/docker/Dockerfile.jvm
# at the commit test/build-local-platform.sh builds, with one difference. Red Hat
# publishes the source of a package only as long as its version is current, so
# the base's packages are brought to the current release, whose sources are in
# the UBI repositories (#1527). Built with the fork's AllInOneRunner as context.
FROM eclipse-temurin:21-jre-ubi9-minimal
RUN microdnf -y update --nodocs && microdnf clean all
WORKDIR /usr/src/scorpio
COPY target/quarkus-app ./
EXPOSE 9090
CMD java --enable-native-access=ALL-UNNAMED -jar quarkus-run.jar
