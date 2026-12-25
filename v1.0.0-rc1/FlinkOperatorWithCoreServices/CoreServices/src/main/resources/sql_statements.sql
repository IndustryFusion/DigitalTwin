INSERT INTO ngsild_updates
SELECT
  'update',
  true,
  true,
  '[{"id":"' || id || '",' || LISTAGG(attributeagg) || '}]'
FROM (
  SELECT
    window_start,
    window_end,
    entityId AS id,
    '"' || name || '":[' || LISTAGG(indexagg) || ']' AS attributeagg
  FROM (
    SELECT
      window_start,
      window_end,
      entityId,
      name,

      /* build the JSON fragment for this attribute */
      '{'
      /* The EVENT time. This used to read `ts`, which was observedAt only
         because the bridge put it in the record stamp. `ts` is the write time
         now, so reading it here would stamp every attribute written back to
         Scorpio with the moment we happened to forward it. */
      || '"observedAt":"'
         || DATE_FORMAT(COALESCE(`observedAt`, `ts`), 'yyyy-MM-dd''T''HH:mm:ss.')
         /* zero-padded: '.10Z' would mean 10ms rendered as if it were 100ms,
            and unpadded fractions break the fixed-width ISO form that makes
            lexical comparison equal chronological comparison */
         || LPAD(CAST(EXTRACT(MILLISECOND FROM COALESCE(`observedAt`, `ts`)) AS STRING), 3, '0') || 'Z",'
      || '"type":"' || type || '",'
      || '"datasetId":"' 
         || IF(datasetId IS NOT NULL, datasetId, '@none') || '"'
      || CASE
           WHEN type LIKE '%/Relationship' THEN
             ',"object":"' || attributeValue || '"'
           WHEN type LIKE '%/JsonProperty' THEN
             ',"json":' || attributeValue
           WHEN type LIKE '%/ListProperty' THEN
             ',"valueList":'
             || IF(deleted = TRUE, '[]', attributeValue)
           WHEN type LIKE '%/GeoProperty'
             OR type LIKE '%/Property' THEN
             /* differentiate @id, @json, @value, or default */
             CASE
               WHEN nodeType = '@id' THEN
                 ',"value":{"@id":"' || attributeValue || '"}'
               WHEN nodeType = '@json' THEN
                 ',"value":' || attributeValue
               WHEN nodeType = '@value' THEN
                 /* a bare @value is only valid unquoted JSON when it IS a
                    JSON literal (number, boolean). A string value -- an ISO
                    timestamp a rule copied from an observedAt, for instance --
                    must be quoted, or the whole ngsild_updates record is
                    unparseable and the bridge drops it. A null never gets
                    here: it is filtered out after the ranking below. */
                 CASE
                   WHEN REGEXP(attributeValue, '^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$')
                        OR attributeValue IN ('true', 'false') THEN
                     ',"value":' || attributeValue
                   ELSE
                     ',"value":"' || attributeValue || '"'
                 END
               ELSE
                 ',"value":"' || attributeValue || '"'
             END
           ELSE
             /* fallback */
             ',"value":"' || attributeValue || '"'
         END
      || '}'
      AS indexagg

    FROM (
      SELECT
        *,
        ROW_NUMBER() OVER (
          PARTITION BY entityId, name, datasetId, window_start, window_end
          /* The window is one millisecond and `ts` is its descriptor, so every
             row in a window shares the same ts and ORDER BY ts alone is a
             TOTAL tie for a key -- the winner was whichever row the operator
             happened to hold. That matters most for the case this pipeline
             exists to carry: a value and its delete are stamped with the same
             timestamp on purpose, so they land in the SAME window and the
             writeback picked between them arbitrarily. The offset is strictly
             monotonic per partition, so it resolves the tie by arrival without
             disturbing the event-time ordering above it. */
          ORDER BY COALESCE(`observedAt`, `ts`) DESC, `offset` DESC
        ) AS row_num
      FROM TABLE(
        TUMBLE(
          TABLE attributes,
          DESCRIPTOR(ts),
          INTERVAL '0.001' SECOND
        )
      )
      WHERE
        entityId   IS NOT NULL
        AND parentId IS NULL
        AND (synced IS NULL OR synced = FALSE)
    ) AS ranked_data
    WHERE row_num = 1
      /* NGSI-LD forbids null values (ETSI GS CIM 009 V1.9.1, clause 4.5.0)
         and Scorpio refuses them, which loses the whole update. A null means
         no value is known, so nothing is delivered for this instance and the
         broker keeps its last known value. The filter sits AFTER the ranking
         on purpose: the latest row decides, a null must never let an older
         value of the same instance win instead. IS DISTINCT FROM keeps rows
         whose nodeType is unset. */
      AND (nodeType IS DISTINCT FROM '@value'
           OR attributeValue IS DISTINCT FROM 'null')
  ) AS filtered_data
  /* A fragment that is NULL cannot be delivered either (#1214): a JSON null a
     rule writes arrives as a SQL NULL attributeValue, which the filter above
     does not see, and `||` with a NULL operand is NULL. LISTAGG skips NULLs,
     so an entity with nothing else left produced a record with entities:
     null, which the updates bridge cannot process. Filtering on the fragment
     drops exactly what cannot be written: an entity with nothing left forms
     no group and produces no record. A deleted ListProperty keeps its
     fragment ("valueList":[]), so deletes are unchanged. */
  WHERE indexagg IS NOT NULL
  GROUP BY window_start, window_end, entityId, name
) AS aggregated
GROUP BY window_start, window_end, id;

insert into
    attributes_writeback
select
    id,
    parentId,
    entityId,
    name,
    nodeType,
    valueType,
    `type`,
    `attributeValue`,
    `datasetId`,
    `unitCode`,
    `lang`,
    `deleted`,
    `synced`
from
    (
        select
            id,
            last_value(parentId) as parentId,
            last_value(entityId) as entityId,
            last_value(name) as name,
            last_value(nodeType) as nodeType,
            last_value(valueType) as valueType,
            last_value(`type`) as `type`,
            last_value(`attributeValue`) as `attributeValue`,
            `datasetId` as `datasetId`,
            last_value(`unitCode`) as `unitCode`,
            last_value(`lang`) as `lang`,
            last_value(`deleted`) as `deleted`,
            last_value(`synced`) as `synced`,
            TUMBLE_START(
                ts,
                INTERVAL '0.001' SECOND
            ),
            TUMBLE_END(
                ts,
                INTERVAL '0.001' SECOND
            )
        from
            attributes_insert
        group by
            `id`,
            `datasetId`,
            TUMBLE(
                ts,
                INTERVAL '0.001' SECOND
            )
    );
