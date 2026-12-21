# Upgrade

An upgrade brings every part of the platform to a new version (`mainVersion`). The binding steps are in
[Upgrading the platform](../../helm/README.md#upgrading-the-platform); in short:

1. **Back up**: the databases ([S3 backups and recovery](../../helm/README.md#s3-backups-and-database-recovery)).
2. **Flink operator and Core Services**: `bash install_operators.sh flink` in a checkout of the new version.
3. **Keycloak**, when the new version brings another Keycloak version: steps 1 to 4 of
   [Keycloak on upgrade and rollback](../../helm/README.md#keycloak-on-upgrade-and-rollback), before the other charts.
4. **Velero's chart**: `bash install_operators.sh velero`.
5. **The charts**: `./helmfile sync`, with the same environment and options as at the installation.
6. **The validation**: deploy it again, as after an installation.
7. **Check** the operator's image and that Core Services runs a new job.

What changes on the way, and how to go back:

- [Kafka topics on upgrade and uninstall](../../helm/README.md#kafka-topics-on-upgrade-and-uninstall)
- [Debezium on upgrade and rollback](../../helm/README.md#debezium-on-upgrade-and-rollback)
- [Keycloak on upgrade and rollback](../../helm/README.md#keycloak-on-upgrade-and-rollback): never start an older
  Keycloak on a database a newer one has migrated.
- [Fuseki access](../../helm/README.md#fuseki-access-on-upgrade) and
  [context broker egress](../../helm/README.md#context-broker-egress-on-upgrade) on upgrade.
