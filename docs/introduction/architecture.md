# Architecture at a glance

The platform runs on Kubernetes. Its parts are installed by Helm charts through one `helmfile`
([Deployment in detail](../../helm/README.md)).

```text
 machines ──OPC UA──▶ dataservice ──▶ IoT agent ──MQTT──▶ MQTT bridge ──▶ Kafka
                                                                           │
            ┌──────────────────────── NGSI-LD context broker (Scorpio) ◀──┘
            │                                   │ change capture (Debezium)
            ▼                                   ▼
     TimescaleDB (history)               Kafka topics of entities and attributes
                                                │
           KMS package ──KMS deployer──▶ Flink: the validation (SHACL and SPARQL as Streaming SQL)
           (model, knowledge, shapes)           │
                                                ▼
                                    Core Services ──▶ iff.alerts ──▶ Alerta ──▶ XANA, operators
```

| Part | What it does | Read more |
|---|---|---|
| Dataservice, IoT agent | read OPC UA servers and send attribute values to the platform | [Dataservice](../../semantic-model/dataservice/README.md), [IoT agent](../../NgsildAgent/README.md) |
| Kafka bridges | carry values between MQTT, Kafka, the broker and Alerta | [Kafka bridges](../../KafkaBridge/README.md) |
| Context broker (Scorpio) | holds the twin: every entity and attribute, NGSI-LD | [Context broker](../../helm/charts/scorpio/README.md) |
| Keycloak | identities, roles and tokens of users and services | [Deployment in detail](../../helm/README.md) |
| KMS package and deployer | the model of a factory: instances, knowledge, rules; deployed as one package | [KMS packages](../../semantic-model/kms/README.md), [KMS deployer](../../helm/charts/kms-deployer/README.md) |
| Validation (shacl2flink, Flink) | checks every change against the rules, as streaming SQL | [SHACL to Flink](../../semantic-model/shacl2flink/README.md) |
| Core Services, Alerta | forward the validation's verdicts as alerts and show them | [Timing of alerts](../../helm/README.md#timing-of-alerts) |
| Fuseki | the knowledge graph for queries and tools | [Fuseki](../../helm/charts/fuseki/README.md) |
| SemForge | the editor and command line for KMS packages | [SemForge SDK](../../semantic-model/SemForge-SDK/README.md) |
| XANA | the AI assistant: diagnosis, documents (RAG), the machine builder conversation | [XANA](../xana/index.md) |

The streaming semantics and the recovery model are explained in [Architecture and background](../architecture/index.md).
