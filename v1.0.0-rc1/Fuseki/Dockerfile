ARG FUSEKI_VERSION=6.1.0
# Ubuntu, not Alpine: Alpine's packages bring no license text (#1527)
ARG JAVA_IMAGE=eclipse-temurin:21-jre-noble

FROM ${JAVA_IMAGE}

ARG FUSEKI_VERSION
ARG FUSEKI_DOWNLOAD=https://archive.apache.org/dist/jena/binaries/apache-jena-fuseki-${FUSEKI_VERSION}.tar.gz

RUN curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors "${FUSEKI_DOWNLOAD}" -o /tmp/fuseki.tar.gz && \
    tar -xzf /tmp/fuseki.tar.gz -C /opt && \
    mv /opt/apache-jena-fuseki-${FUSEKI_VERSION} /opt/fuseki && \
    rm /tmp/fuseki.tar.gz

RUN groupadd --system fuseki && useradd --system --gid fuseki --home-dir /fuseki fuseki && \
    mkdir -p /fuseki/databases && \
    chown -R fuseki:fuseki /fuseki /opt/fuseki

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV JVM_ARGS="-Xmx2048m -Xms512m"
ENV FUSEKI_REALMS="iff"

WORKDIR /opt/fuseki

USER fuseki

EXPOSE 3030

ENTRYPOINT ["/entrypoint.sh"]
