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
# The KMS deployer (openspec gh-1328-kms-deployer): the deploy recipes of
# shacl2flink as they run on a laptop, with their tools, and the Job's
# entrypoint. Built from the repository root:
#
#   docker build -f semantic-model/kms-deployer/Dockerfile .
#
# (Dockerfile.dockerignore beside this file keeps the context small.)

FROM python:3.12-slim-bookworm

# The broker's Kafka (Strimzi, helm/charts/kafka) and the platform's helm,
# helm-diff and helmfile (test/prepare-platform.sh); kubectl of the cluster.
ARG KAFKA_VERSION=3.9.0
ARG SCALA_VERSION=2.13
ARG HELM_VERSION=v3.20.2
ARG HELM_DIFF_VERSION=v3.15.9
ARG HELMFILE_VERSION=0.149.0
ARG KUBECTL_VERSION=v1.33.5
ARG YQ_VERSION=v4.44.3
ARG DETIK_VERSION=v1.1.0

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash bats ca-certificates curl jq make openjdk-17-jre-headless procps tar \
    && rm -rf /var/lib/apt/lists/*

ENV HELM_PLUGINS=/opt/helm-plugins
RUN set -eux; \
    get() { curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors "$@"; }; \
    get "https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz" | tar -xz -C /usr/local/bin --strip-components=1 linux-amd64/helm; \
    mkdir -p "${HELM_PLUGINS}"; \
    get "https://github.com/databus23/helm-diff/releases/download/${HELM_DIFF_VERSION}/helm-diff-linux-amd64.tgz" | tar -xz -C "${HELM_PLUGINS}"; \
    get "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" -o /usr/local/bin/kubectl; \
    get "https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/yq_linux_amd64" -o /usr/local/bin/yq; \
    chmod +x /usr/local/bin/kubectl /usr/local/bin/yq; \
    mkdir -p /opt/kafka; \
    get "https://archive.apache.org/dist/kafka/${KAFKA_VERSION}/kafka_${SCALA_VERSION}-${KAFKA_VERSION}.tgz" | tar -xz -C /opt/kafka --strip-components=1; \
    rm -rf /opt/kafka/site-docs; \
    helm version --short; kubectl version --client; yq --version; /opt/kafka/bin/kafka-topics.sh --version

# Python: shacl2flink's build (without apache-flink, which no build script
# imports), the SemForge SDK and the broker client.
COPY semantic-model/shacl2flink/requirements.txt /tmp/requirements-shacl2flink.txt
RUN grep -v '^apache-flink' /tmp/requirements-shacl2flink.txt > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt requests==2.32.5 \
    && rm /tmp/requirements*.txt
COPY semantic-model/SemForge-SDK /opt/kms-deployer/semantic-model/SemForge-SDK
RUN pip install --no-cache-dir /opt/kms-deployer/semantic-model/SemForge-SDK

RUN useradd --uid 1000 --create-home deployer
WORKDIR /opt/kms-deployer
COPY --chown=1000:1000 helm helm
RUN curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors \
        "https://github.com/helmfile/helmfile/releases/download/v${HELMFILE_VERSION}/helmfile_${HELMFILE_VERSION}_linux_amd64.tar.gz" \
        | tar -xz -C helm helmfile \
    && chown 1000:1000 helm/helmfile
COPY --chown=1000:1000 test/bats/lib test/bats/lib
RUN set -eux; cd test/bats/lib; for f in detik linter utils; do \
        curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors \
            "https://raw.githubusercontent.com/bats-core/bats-detik/${DETIK_VERSION}/lib/${f}.bash" -o "${f}.bash"; \
    done
COPY --chown=1000:1000 semantic-model/shacl2flink semantic-model/shacl2flink
# the loader of the vendored NGSI-LD contexts that shacl2flink installs (#1420)
COPY --chown=1000:1000 semantic-model/contexts semantic-model/contexts
COPY --chown=1000:1000 semantic-model/kms-deployer semantic-model/kms-deployer
# The hash of the build inputs (the dry-run cache, gh-1328-kms-deployer): a
# dry run of the deployed package built from the same inputs needs no build.
RUN find helm semantic-model/shacl2flink semantic-model/SemForge-SDK -type f \
        -not -path '*/tests/*' -not -path '*/__pycache__/*' -print0 \
    | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1 > BUILD_ID

USER 1000
ENV HOME=/home/deployer \
    KAFKA_HOME=/opt/kafka \
    PYTHONPATH=/opt/kms-deployer/semantic-model/kms-deployer \
    PYTHONUNBUFFERED=1
WORKDIR /opt/kms-deployer/semantic-model/kms-deployer
CMD ["python3", "-m", "kms_deployer.main"]
