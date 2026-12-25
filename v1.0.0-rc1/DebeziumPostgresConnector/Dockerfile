FROM quay.io/strimzi/kafka:0.45.0-kafka-3.9.0 AS plugin
# Debezium 3.1.3.Final (#976): the last release line built against Kafka
# Connect 3.9.0, the runtime of this image. 3.1 is no longer maintained
# upstream. The maintained line (3.2 and later, built against Kafka 4.x) is
# not usable here: its PostgreSQL connector shares a static, unsynchronized
# column-modifier cache between all tasks of a worker, and with the
# platform's two connectors in one worker a task fails intermittently with a
# ConcurrentModificationException. The move to a maintained release, with
# Kafka 4.x, is #1445.
ARG DEBEZIUM_VERSION=3.1.3.Final
# SHA-256 of debezium-connector-postgres-3.1.3.Final-plugin.tar.gz, as Maven
# Central publishes it (.sha256).
ARG DEBEZIUM_SHA256=2ed3f0b1dd3ee3b1180cc975e0464b675cca5f972db6a9ae3a75f5376874f652
ARG DEBEZIUM_URL=https://repo1.maven.org/maven2/io/debezium/debezium-connector-postgres/${DEBEZIUM_VERSION}/debezium-connector-postgres-${DEBEZIUM_VERSION}-plugin.tar.gz
USER root:root
# The archive is optional in the build context (fetch-plugin.sh, the CI cache):
# its pattern may match nothing. fetch-verified.sh keeps it only with the
# pinned checksum.
COPY fetch-verified.sh debezium-connector-postgres.tar.g[z] /tmp/
RUN sh /tmp/fetch-verified.sh "${DEBEZIUM_URL}" "${DEBEZIUM_SHA256}" /tmp/debezium-connector-postgres.tar.gz && \
    mkdir -p /plugins && \
    tar -xzf /tmp/debezium-connector-postgres.tar.gz -C /plugins

# The snapshot mode always_from_slot (openspec gh-1518-connect-keeps-deletions),
# compiled against the plugin's Debezium and checked: Debezium has to find it
# by its name. The JDK is in this stage only.
FROM eclipse-temurin:17-jdk AS snapshotter
COPY --from=plugin /plugins/debezium-connector-postgres/ /plugin/
COPY --from=plugin /opt/kafka/libs/ /kafka-libs/
COPY snapshotter/ /src/
RUN mkdir /out && \
    javac --release 17 -cp '/plugin/*:/kafka-libs/*' -d /out $(find /src -name '*.java') && \
    cp -r /src/META-INF /out/ && \
    java -cp '/out:/plugin/*:/kafka-libs/*' io.industryfusion.debezium.CheckSnapshotter && \
    rm /out/io/industryfusion/debezium/CheckSnapshotter.class && \
    jar cf /debezium-always-from-slot.jar -C /out .

# A stage of its own, so that the copied archive is in no layer of the image.
FROM quay.io/strimzi/kafka:0.45.0-kafka-3.9.0
# The base is RHEL 9.5 of February 2025, and Red Hat publishes the source of a
# package only as long as its version is current. Its packages are brought to
# the current release, whose sources are in the UBI repositories (#1527).
USER root
RUN microdnf -y update --nodocs && microdnf clean all
COPY --from=plugin /plugins/ plugins/
COPY --from=snapshotter /debezium-always-from-slot.jar plugins/debezium-connector-postgres/
USER 1001
