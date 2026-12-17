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
# The last step of every image we publish (#1527): the license files and the
# labels. test/finish-image.sh builds it on top of the finished image, so no
# Dockerfile has to know of it, and Scorpio's image gets the same.
ARG IMAGE
FROM ${IMAGE}
COPY --chown=0:0 licenses/ /licenses/
ARG LICENSES SOURCE REVISION VERSION BASE_NAME BASE_DIGEST
# licenses: of the project itself; /licenses/README.md says where the rest is
LABEL org.opencontainers.image.licenses="${LICENSES}" \
      org.opencontainers.image.source="${SOURCE}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.base.name="${BASE_NAME}" \
      org.opencontainers.image.base.digest="${BASE_DIGEST}"
