# Kafka Bridges

1. Alerta bridge, a service which listens at a specific Kafka topic and forwards the data to Alerta.
2. NgsildUpdates bride, a service which listens at a specific Kafka topic and forwards data to the scorpio/Ngsild broker.
3. DebeziumBridge, a service which listens to debezium updates on ngsild entities and forward them to specific topics.
4. Timescaledb Bridge, a service which listens at specific Kafka topic and forwards data to timescaledb(tsdb) running in postgres database

## Alerta Bridge

This service listens to the topic defined in the values file of `helmfile` in `kafkaBridge.ngsildUpdates.listenTopic` adn defaults to `iff.alerts.` Example message is shown below:

```
{
    "resource": "test",
    "event": "test",
    "environment": "Development",
    "service": [ "Digital Twin" ],
    "severity": "critical",
    "customer": "customerB"
}
```

Note that the object has to be sent to kafka without `\n`, e.g. assuming that this is stored in `alerta.json` you can send it with `kafkacat` like this:

```
cat alerta.json | tr -d '\n' | kafkacat -P -t iff.alerts -b my-cluster-kafka-bootstrap:9092
```

## NgsildUpdates Bridge

This service listen to the topic defined in the values file of `helmfile` in `kafkaBridge.ngsildUpdates.listenTopic` and defaults to `iff.ngsildUpdates`. The JSON object expects 3 fields:

* op - can be "update" or "upsert"
  * update is using the `entitiyOperations/update` NGSI-LD endpoint. With this endpoint existing entities can be updated.
  * upsert is using the `entitiyOperations/upsert` NGSI-LD endpoint. With this endpoint new entities can be created or an existing one can be updated.
* overwriteOrReplace - "true" or true, "false" or false
  * This flag influences the behavior of the update or upsert operation. If `op=update` then it sets the `options=overwrite` parameter if it is `true`. If `op=upsert` and it is `true`, the entities are upserted with `options=replace`. If `op=upsert` and it is `false`, the new entities are created with a batch create and the existing ones are appended to with a batch update with `options=noOverwrite`, so that no existing attribute is overwritten.
* noForward - optional, "true" or true: the change is not forwarded back to Kafka by the debezium bridge. The bridge sets a fresh `kafkaSyncOn` attribute on every entity, by which the debezium bridge recognises the change.
  * **Not supported:** `op=upsert` with `overwriteOrReplace=false` and `noForward=true`. Appending with `noOverwrite` keeps an existing entity's `kafkaSyncOn`, so the debezium bridge would forward the appended attributes. The bridge refuses such a message with a logged error and sends nothing (#1217).
* entities: Array of valid [NGSI-LD](https://www.etsi.org/deliver/etsi_gs/CIM/001_099/009/01.05.01_60/gs_CIM009v010501p.pdf) entities

Example request

```
{
    "op": "update",
    "overwriteOrReplace": "true",
    "entities": [
      {
        "@context": "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld",
        "id": "urn:filter:1",
        "type": "https://industry-fusion.com/types/v0.9/filter",
        "https://industry-fusion.com/types/v0.9/state": {
          "type": "Property",
          "value": "OFF"
        },
        "https://industry-fusion.com/types/v0.9/strength": {
          "type": "Property",
          "value": "0.4"
        },
        "https://industry-fusion.com/types/v0.9/hasCartridge": {
          "type": "Relationship",
          "object": "urn:filterCartridge:1"
        }
      }
    ]
}
```

Note that the object has to be sent to kafka without `\n`, e.g. assuming that this is stored in `ngsildUpdates.json` you can send it with `kafkacat` like this:

```
cat ngsildUpdates.json | tr -d '\n' | kafkacat -P -t iff.alerts -b my-cluster-kafka-bootstrap:9092
```


## Debezium Bridge

The debezium bridge maps the updates from the NGSILD entity tabe to StreamingSQL tables.
Concept TBD.

### Its input: the Debezium records of the entity table

The Kafka Connect image runs the Debezium PostgreSQL connector 3.1.3.Final
(`DebeziumPostgresConnector/Dockerfile`, #976). The connector
`entity-table-connector` (`helm/charts/kafka/templates/kafkaConnector.yml`)
writes every change of Scorpio's `public.entity` table to
`iff.ngsild.public.entity`, as JSON without schemas:

- the key: `{"id": "<entity id>"}`;
- the value: the Debezium envelope with `before` and `after` (the table's
  row: `id`, `entity` as JSON text, `createdat` and `modifiedat` in
  microseconds, `location` as `{"wkb", "srid"}`, `e_types`, `scopes`; the
  table has REPLICA IDENTITY FULL, so an update carries its `before`), `op`
  (`r` snapshot, `c`, `u`, `d`), `source`, `ts_ms`, `ts_us`, `ts_ns` and
  `transaction`;
- a delete is the `d` record followed by a tombstone (a record without value).

The bridge reads only `before` and `after`, and skips a tombstone.
Debezium 3.1.3 added `ts_us` and `ts_ns` (in the envelope and in `source`)
to what 1.8.1 wrote, writes its version into `source.version`, and marks the
first record of a snapshot `source.snapshot: "first"` (1.8.1: `"true"`).
`test/debezium-records` pins the records, the topic names and the two log
lines the platform watchdog and `shacl_resync.sh` match.

### The time of a change

The Debezium bridge stamps each attribute record with a time (`observedAt`), and the newest one wins in the validation and in the history:

- a value with `observedAt` in the context broker: that one;
- a value with `modifiedAt` only: that one;
- a value with neither, and a deletion: the time the database made the change, which Debezium sends with each record (`source.ts_ms`; for a snapshot the time of the snapshot). Only a record without it gets the time it is processed.

So a bridge that reads its changes late still puts them in the right order: an entity deleted and created again counts as existing. A value observed before a deletion that came after it stays deleted, on purpose: it doesn't undo the deletion. The clocks of the context broker and of the database have to agree to within the time between a deletion and the re-creation after it: measured, a script that re-creates at once leaves about 10 ms. NTP keeps the nodes within a few milliseconds.

## TimescaledDB Bridge

This service which listens at specific Kafka topic ("entityTopic": "iff.ngsild.entities","attributeTopic": "iff.ngsild.attributes") and forwards NGSI-LD data to timescaledb(tsdb) running in postgres database.

* entities: Array of valid [NGSI-LD](https://www.etsi.org/deliver/etsi_gs/CIM/001_099/009/01.05.01_60/gs_CIM009v010501p.pdf) entities

Data stored in the hypertable "entities" and "attributes" of timescaledb database "tsdb" in below format as per received data on kafka topic  "entityTopic": "iff.ngsild.entities","attributeTopic": "iff.ngsild.attributes" respectively:

```
tsdb=# \dt
          List of relations
 Schema |    Name    | Type  | Owner
--------+------------+-------+-------
 public | attributes | table | ngb
 public | entities   | table | ngb

tsdb=# select * from entities;
                   id                   |         observedAt         |         modifiedAt         |           type           | deleted
----------------------------------------+----------------------------+----------------------------+--------------------------+---------
 urn:iff:test1:PGtOQmSFbpSHk0VyIkvrtOgG | 2025-02-20 22:45:00.683+00 | 2025-02-20 22:45:00.683+00 | https://example.com/type | f

tsdb=# select * from attributes;
                                             id                                             | parentId |         observedAt         |         modifiedAt         |                entityId                |                     attributeId                     |               attributeType               | datasetId | nodeType |                                                                        value                                                                        |                valueType                | unitCode | lang | deleted
--------------------------------------------------------------------------------------------+----------+----------------------------+----------------------------+----------------------------------------+-----------------------------------------------------+-------------------------------------------+-----------+----------+-----------------------------------------------------------------------------------------------------------------------------------------------------+-----------------------------------------+----------+------+---------
 urn:iff:test2:Nn8LlSw7W0Dy71NvCjMdVwGh\https://industry-fusion.com/types/v0.9/relationship |          | 2025-02-20 22:44:50.199+00 | 2025-02-20 22:44:50.199+00 | urn:iff:test2:Nn8LlSw7W0Dy71NvCjMdVwGh | https://industry-fusion.com/types/v0.9/relationship | https://uri.etsi.org/ngsi-ld/Relationship | @none     | @id      | urn:iff:test3:Nn8LlSw7W0Dy71NvCjMdVwGh                                                                                                              |                                         |          |      | f
 urn:iff:test4:gGSfSuCAbIQW0kdfFDTfOcEY\https://industry-fusion.com/types/v0.9/state        |          | 2025-02-20 22:44:55.454+00 | 2025-02-20 22:44:55.454+00 | urn:iff:test4:gGSfSuCAbIQW0kdfFDTfOcEY | https://industry-fusion.com/types/v0.9/state        | https://uri.etsi.org/ngsi-ld/Property     | @none     | @value   | 1                                                                                                                                                   | http://www.w3.org/2001/XMLSchema#string |          |      | f
 urn:iff:test5:mVTt9EQzgkTBwrzemFUrBonE\https://industry-fusion.com/types/v0.9/geoproperty  |          | 2025-02-20 22:45:05.898+00 | 2025-02-20 22:45:05.898+00 | urn:iff:test5:mVTt9EQzgkTBwrzemFUrBonE | https://industry-fusion.com/types/v0.9/geoproperty  | https://uri.etsi.org/ngsi-ld/GeoProperty  | @none     | @json    | {"@type":["https://purl.org/geojson/vocab#Point"],"https://purl.org/geojson/vocab#coordinates":[{"@list":[{"@value":13.3698},{"@value":52.5163}]}]} | https://purl.org/geojson/vocab#Point    |          |      | f
(3 rows)
 
```

### Writing the history

The bridge writes up to 500 records with one statement, with the same result as writing them one by one: the last value of a key wins. When the database refuses a row, it writes these records one by one and drops only that row. Measured on a laptop with a local TimescaleDB: about 17,000 records/s, against 375/s with one statement for each record.

## MQTT Bridge: while Kafka isn't reachable

The bridge doesn't need Kafka to start: the same pod answers EMQX's authentication, so it is `Ready` as soon as that works. Without Kafka it keeps trying to connect, every few seconds. It ends itself, and Kubernetes restarts it, when

- it had no Kafka producer for `mqtt.kafka.maxProducerConnectMs` (15 minutes), also when no message waits,
- a message waited for `mqtt.kafka.maxDeliveryStallMs` (5 minutes), or
- more than `mqtt.kafka.maxBufferedMessages` (50000) messages wait.

No value is acknowledged to the MQTT broker before it is in Kafka (`mqtt.kafka.awaitDelivery`). The bridge's log says `Could not connect Kafka producer` for each failed attempt.

## When the other side can't be reached

The Debezium bridge, the NGSI-LD updates bridge and the TimescaleDB bridge count a record as done only when it was passed on. When Kafka doesn't take a change, or the context broker can't be reached, isn't ready (`429`, `502`, `503`, `504`) or no token can be had, or the history's database can't be reached or isn't ready, the record comes again, before any later one of its partition, until it is delivered. The log says `it comes again` each time, and `The same record keeps coming` with its offset after 5, 10, 20 … times.

A record that can't be processed, or that Kafka, the context broker or the database refuses, is logged and dropped, so that it doesn't block the ones behind it. `500` counts as refused.

One case looks like an outage and isn't: a record at which the context broker closes the connection, or for which a proxy answers `504` each time. It comes again until someone skips it, since the bridge doesn't drop on a guess. The log names its offset; to skip it, stop the bridge and set the offset of its consumer group one further (`kafka-consumer-groups.sh --reset-offsets`).

Two limits after a long outage:

- Kafka keeps the records of these topics for 1 hour by default and for 8 hours in the production environment (`kafkaBridge.*.*Retention` in the values). What waits for longer is lost. The TimescaleDB and the Debezium bridge then go on with the oldest record that is still there; for the Debezium bridge the next complete snapshot of the connector brings the current state of what was lost. The updates bridge goes on with the newest one, so the context broker misses these changes until the next update of each value.
- While the other side is away, a bridge ends itself after a few seconds of retries, so its pod isn't ready. Kubernetes restarts it with a growing delay, so it can take up to 5 minutes until it goes on after the other side is back. Nothing is lost in that time.

## MQTT Bridge: MQTT topics

The MQTT bridge answers EMQX's authentication (`/auth`) and authorization (`/acl`) requests. What a client may do depends on how it signed in:

| Client | Sparkplug topics `spBv1.0/<realm>/…` | Other topics |
|---|---|---|
| The broker admin (`mqtt.adminUsername`) | all | all |
| A device (a device token, user name = device id) | publish and subscribe for its own device | denied |
| A user with a `Factory-Admin` or `Factory-Reader` role on the `scorpio` client | subscribe in the token's realm only; publish denied | only the notification topics below |

### Notification topics

An NGSI-LD subscription can notify over MQTT: its endpoint is `mqtt://<user>:<token>@<broker>/<topic>`, and Scorpio publishes each notification to `<topic>` with that token. So a factory user's subscription needs the right to publish, and the user needs the right to subscribe, on the same topic. These are the only topics outside Sparkplug a factory user may use:

- `notifications/<realm>/<topic>`: `<realm>` must be the realm of the token (the last segment of its issuer), and `<topic>` has one level or more. Wildcards (`+`, `#`) are allowed only below the realm, e.g. `notifications/iff/#`. A topic in another realm, a wildcard in place of the realm, or any other topic is denied.
- During the transition only: the legacy prefixes in `mqtt.legacyNotificationTopicPrefixes` (chart value `mqtt.bridge.legacyNotificationTopicPrefixes`, default `xana/explorer/`), which XANA's live updates use today. They carry no realm, so they are allowed only for a topic without wildcards. The list is removed once XANA has moved under `notifications/<realm>/`.

The prefix is `mqtt.notificationTopicPrefix` (chart value `mqtt.bridge.notificationTopicPrefix`, default `notifications`). Factory-Admin and Factory-Reader get the same rights here.
