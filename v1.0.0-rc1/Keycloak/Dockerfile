ARG KEYCLOAK_VERSION="26.8.3"

FROM alpine:3 AS keycloak-modules-builder

RUN apk add zip

RUN mkdir /deployments

ADD iff-js-providers /modules/iff-js-providers

WORKDIR /modules/iff-js-providers
RUN zip -r iff-js-providers.jar *
RUN cp ./iff-js-providers.jar /deployments

# The login theme takes PatternFly from Keycloak's common resources
# (stylesCommon in theme.properties), so the themes need no npm install.
COPY --chown=1000 themes /themes
WORKDIR /themes
RUN zip -r fusion.jar theme META-INF && cp fusion.jar /deployments/fusion.jar

FROM quay.io/keycloak/keycloak:${KEYCLOAK_VERSION} AS keycloak-upstream

# Keycloak's image has no package manager, and Red Hat publishes the source of
# a package only as long as its version is current. So its packages are
# brought to the current release in a UBI stage, and only the files of the
# packages that changed, with the package database, go into the image (#1527).
FROM registry.access.redhat.com/ubi9/ubi AS keycloak-update
COPY --from=keycloak-upstream / /mnt/rootfs
RUN set -e; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | sort > /before; \
    dnf --installroot /mnt/rootfs --releasever 9 --setopt install_weak_deps=false --nodocs -y update; \
    dnf --installroot /mnt/rootfs clean all; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | sort > /after; \
    mkdir /out; \
    for package in $(comm -13 /before /after); do \
        rpm --root /mnt/rootfs -ql "$package" | grep -v '^(contains no files)$' \
            | while read -r file; do if [ -e "/mnt/rootfs$file" ]; then echo "${file#/}"; fi; done; \
    done > /files; \
    echo var/lib/rpm >> /files; \
    tar -C /mnt/rootfs --no-recursion -cf - -T /files | tar -C /out -xf -; \
    tar -C /mnt/rootfs -cf - var/lib/rpm | tar -C /out -xf -; \
    echo "updated: $(comm -13 /before /after | tr '\n' ' ')"

FROM quay.io/keycloak/keycloak:${KEYCLOAK_VERSION}

COPY --from=keycloak-update /out/ /

COPY --from=keycloak-modules-builder --chown=1000 /deployments/fusion.jar /opt/keycloak/providers/fusion.jar

COPY --from=keycloak-modules-builder --chown=1000 /deployments/iff-js-providers.jar /opt/keycloak/providers/iff-js-providers.jar

RUN /opt/keycloak/bin/kc.sh build --db=postgres --health-enabled=true --metrics-enabled=true --features=scripts
