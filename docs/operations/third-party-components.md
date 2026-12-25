# Third-party components

The platform's Helm charts install these components, which the project does not publish itself. Each is under the
license named here at the version the charts use. The project's own images and what they contain are described in
[THIRD-PARTY-LICENSES.md](https://github.com/IndustryFusion/DigitalTwin/blob/main/THIRD-PARTY-LICENSES.md) and in
`/licenses` of each image.

| Component | Version | License |
|---|---|---|
| EMQX | 5.8.8 | [Apache-2.0](https://github.com/emqx/emqx/blob/v5.8.8/LICENSE) |
| EMQX operator | 2.2.29 | [Apache-2.0](https://github.com/emqx/emqx-operator/blob/2.2.29/LICENSE) |
| Redis | 7.2.17 | [BSD-3-Clause](https://github.com/redis/redis/blob/7.2.17/COPYING) |
| Strimzi | 0.45.1 | [Apache-2.0](https://github.com/strimzi/strimzi-kafka-operator/blob/0.45.1/LICENSE) |
| Apache Kafka | 3.9.0 | [Apache-2.0](https://github.com/apache/kafka/blob/3.9.0/LICENSE) |
| Keycloak | 26.8.3 | [Apache-2.0](https://github.com/keycloak/keycloak/blob/26.8.3/LICENSE.txt) |
| Postgres operator (Zalando) | v1.9.0 | [MIT](https://github.com/zalando/postgres-operator/blob/v1.9.0/LICENSE) |
| Spilo (PostgreSQL) | 3.2-p1 | [Apache-2.0](https://github.com/zalando/spilo/blob/3.2-p1/LICENSE) |
| Alerta | 9.0.4 | [Apache-2.0](https://github.com/alerta/alerta/blob/v9.0.4/LICENSE) |
| Scorpio (IndustryFusion fork, built by the platform) | 2e99ae379ea9 | [BSD-3-Clause](https://github.com/IndustryFusion/ScorpioBroker/blob/2e99ae379ea9/LICENSE) |
| SeaweedFS | 4.46 | [Apache-2.0](https://github.com/seaweedfs/seaweedfs/blob/4.46/LICENSE) |
| Velero | v1.16.2 | [Apache-2.0](https://github.com/vmware-tanzu/velero/blob/v1.16.2/LICENSE) |
| Velero plugin for AWS | v1.12.2 | [Apache-2.0](https://github.com/vmware-tanzu/velero-plugin-for-aws/blob/v1.12.2/LICENSE) |
| cert-manager | 1.9.1 | [Apache-2.0](https://github.com/cert-manager/cert-manager/blob/v1.9.1/LICENSE) |
| Reloader | v1.0.67 | [Apache-2.0](https://github.com/stakater/Reloader/blob/v1.0.67/LICENSE) |
| PostgREST | v12.0.0 | [MIT](https://github.com/PostgREST/postgrest/blob/v12.0.0/LICENSE) |
| nginx | 1.31-alpine | [BSD-2-Clause](https://nginx.org/LICENSE) |
| BusyBox | 1.28 | [GPL-2.0-only](https://github.com/mirror/busybox/blob/1_28_stable/LICENSE) |
| curl | 8.11.1 | [curl](https://github.com/curl/curl/blob/curl-8_11_1/COPYING) |
| kubectl (Bitnami) | 1.28-debian-11 | [Apache-2.0](https://github.com/kubernetes/kubectl/blob/v0.28.0/LICENSE) |
| Python (Fuseki access proxy) | 3.11-slim | [PSF-2.0](https://docs.python.org/3.11/license.html) |

## Versions with licenses that are not open source

Two of these components have later versions under licenses that are not open source:

- **EMQX** 5.9 and later are under the Business Source License 1.1.
- **Redis** 7.4 and later are under RSALv2 or SSPLv1, 8.0 and later also under AGPLv3.

A check in the build fails when either reaches such a version (Redis is pinned to an exact 7.2 release, so that a
floating tag can't move past it), unless a reviewed exception in `helm/third-party-components.json` names it. The same
check fails when this table and the charts disagree: the versions here are read from the files that set them.
