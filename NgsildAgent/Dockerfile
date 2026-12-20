#!/bin/bash
# Copyright (c) 2024 IB Systems GmbH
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

FROM node:22

ADD . /app

RUN groupadd -g 1001 agent && useradd -u 1001 -g agent -ms /bin/bash agent

RUN apt-get update && apt-get install -y jq bash curl && apt-get clean && rm -rf /var/lib/apt/lists/*
RUN mkdir /volume && chown -R agent /volume && mkdir /app/data && chown -R agent /app/data && chown -R agent /app && chmod u+x /app/util/* && chmod u+x /app/data

RUN cp -rf /app/config /volume && rm -f /app/config/config.json && ln -s /volume/config/config.json /app/config/config.json && ln -s /volume/data/device.json /app/data/device.json

RUN KUBECTL_VERSION=$(curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors https://dl.k8s.io/release/stable.txt) && \
    curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors -o kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl"

RUN install -o agent -g agent -m 0755 kubectl /usr/local/bin/kubectl

WORKDIR /app

USER agent

RUN npm --force cache clean

# exactly what package-lock.json pins, without the development dependencies (#1527)
RUN npm ci --omit=dev
# none of the development dependencies ships
RUN node -e 'const d = Object.keys(require("./package.json").devDependencies || {}).filter((m) => require("fs").existsSync("node_modules/" + m)); if (d.length) { console.error("development dependencies in the image: " + d.join(" ")); process.exit(1) }'

EXPOSE 1884
EXPOSE 8000
EXPOSE 41234
EXPOSE 7070

ENTRYPOINT /app/util/entrypoint.sh