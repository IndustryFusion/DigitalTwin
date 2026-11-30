/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package org.industryfusion;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.flink.api.common.typeinfo.TypeInformation;
import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.api.java.typeutils.RowTypeInfo;
import org.apache.flink.streaming.api.datastream.DataStream;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.table.api.DataTypes;
import org.apache.flink.table.api.Schema;
import org.apache.flink.table.api.bridge.java.StreamTableEnvironment;
import org.apache.flink.table.connector.ChangelogMode;
import org.apache.flink.types.Row;
import org.apache.flink.types.RowKind;
import org.apache.flink.util.CloseableIterator;
import org.junit.jupiter.api.Test;

/**
 * The ngsild_updates statement of sql_statements.sql against attributes with a SQL NULL value (#1214). A rule
 * writing a JSON null delivers attributeValue as SQL NULL, not the string 'null'; its JSON fragment is NULL, and
 * an entity with nothing else produced a record with entities: null, which the updates bridge cannot process.
 */
public class NgsildUpdatesNullValueTest {

    private static final long NEVER_QUIET = 3_600_000L;
    private static final String PROPERTY = "https://uri.etsi.org/ngsi-ld/Property";
    private static final String LIST = "https://uri.etsi.org/ngsi-ld/ListProperty";
    private static final LocalDateTime T = LocalDateTime.of(2026, 11, 30, 8, 0, 0, 0);
    private static final Pattern ENTITY_ID = Pattern.compile("^\\[\\{\"id\":\"([^\"]+)\"");

    private static long offset;

    /** An attribute record, with the columns of attributes_source in their order. */
    private static Row attribute(final String entityId, final String name, final String type, final String nodeType,
            final String value, final Boolean deleted, final LocalDateTime observedAt, final LocalDateTime ts) {
        return Row.ofKind(RowKind.INSERT, entityId + "\\" + name, null, entityId, name, nodeType, null, type, value,
            null, null, null, deleted, null, observedAt, ts, offset++);
    }

    /** The statement's SELECT over the given records: entity id -> the entities JSON of its record. */
    private static Map<String, String> updates(final List<Row> records) throws Exception {
        StreamExecutionEnvironment env = StreamExecutionEnvironment.getExecutionEnvironment();
        env.setParallelism(1);
        StreamTableEnvironment tEnv = StreamTableEnvironment.create(env);
        String[] names = {"id", "parentId", "entityId", "name", "nodeType", "valueType", "type", "attributeValue",
            "datasetId", "unitCode", "lang", "deleted", "synced", "observedAt", "ts", "offset"};
        TypeInformation<?>[] types = {Types.STRING, Types.STRING, Types.STRING, Types.STRING, Types.STRING,
            Types.STRING, Types.STRING, Types.STRING, Types.STRING, Types.STRING, Types.STRING, Types.BOOLEAN,
            Types.BOOLEAN, Types.LOCAL_DATE_TIME, Types.LOCAL_DATE_TIME, Types.LONG};
        DataStream<Row> stream = env.fromCollection(records, new RowTypeInfo(types, names));
        Schema.Builder schema = Schema.newBuilder();
        for (int i = 0; i < names.length; i++) {
            schema.column(names[i], i == 11 || i == 12 ? DataTypes.BOOLEAN()
                : i == 13 || i == 14 ? DataTypes.TIMESTAMP(3) : i == 15 ? DataTypes.BIGINT() : DataTypes.STRING());
        }
        tEnv.createTemporaryView("attributes_test", tEnv.fromChangelogStream(stream, schema.build()));
        IdleCatchUpWatermarks.register(tEnv, "attributes_test", "attributes", ChangelogMode.insertOnly(),
            IdleCatchUpWatermarks.strategy(NEVER_QUIET, IdleCatchUpWatermarks.LAG_MILLIS, System::currentTimeMillis,
                true));
        String insert = CoreServices.loadResourceFile("sql_statements.sql").split(";")[0].trim();
        assertTrue(insert.startsWith("INSERT INTO ngsild_updates"), insert);
        String select = insert.substring("INSERT INTO ngsild_updates".length());
        Map<String, String> out = new HashMap<>();
        try (CloseableIterator<Row> it = tEnv.executeSql(select).collect()) {
            while (it.hasNext()) {
                Row r = it.next();
                String entities = (String) r.getField(3);
                if (entities == null) {
                    out.put("<entities: null>", null);
                    continue;
                }
                Matcher id = ENTITY_ID.matcher(entities);
                assertTrue(id.find(), entities);
                out.put(id.group(1), entities);
            }
        }
        return out;
    }

    /** A record of a later millisecond, which closes the windows before it. */
    private static Row flush() {
        LocalDateTime later = T.plusNanos(50_000_000);
        return attribute("urn:flush", "https://example.com/p", PROPERTY, "@value", "1", null, later, later);
    }

    @Test
    public void anEntityWhoseOnlyValueIsNullProducesNoRecord() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(attribute("urn:only", "https://example.com/p", PROPERTY, "@value", null, null, T, T));
        records.add(flush());
        Map<String, String> out = updates(records);
        assertFalse(out.containsKey("<entities: null>"), "a record with entities: null: " + out);
        assertFalse(out.containsKey("urn:only"), out.toString());
        assertTrue(out.containsKey("urn:flush"), "the statement ran: " + out);
    }

    @Test
    public void aNullValueBesideAPlainOneLeavesOnlyThePlainOne() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(attribute("urn:two", "https://example.com/p", PROPERTY, "@value", null, null, T, T));
        records.add(attribute("urn:two", "https://example.com/q", PROPERTY, "@value", "21", null, T, T));
        records.add(flush());
        String entities = updates(records).get("urn:two");
        assertTrue(entities != null && entities.contains("\"https://example.com/q\":[") && entities.contains(
            "\"value\":21"), String.valueOf(entities));
        assertFalse(entities.contains("https://example.com/p"), entities);
    }

    @Test
    public void aLatestNullNeverLetsAnOlderValueOfTheInstanceWin() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(attribute("urn:rank", "https://example.com/p", PROPERTY, "@value", "5", null,
            T.minusNanos(10_000_000), T));
        records.add(attribute("urn:rank", "https://example.com/p", PROPERTY, "@value", null, null, T, T));
        records.add(flush());
        Map<String, String> out = updates(records);
        assertFalse(out.containsKey("urn:rank"), "the older value won: " + out);
    }

    @Test
    public void aDeletedListPropertyIsStillDelivered() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(attribute("urn:list", "https://example.com/l", LIST, null, null, true, T, T));
        records.add(flush());
        String entities = updates(records).get("urn:list");
        assertTrue(entities != null && entities.contains("\"valueList\":[]"), String.valueOf(entities));
    }

    @Test
    public void aPlainValueIsDeliveredAsBefore() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(attribute("urn:plain", "https://example.com/p", PROPERTY, "@value", "7", null, T, T));
        records.add(flush());
        String entities = updates(records).get("urn:plain");
        assertEquals("[{\"id\":\"urn:plain\",\"https://example.com/p\":[{\"observedAt\":\"2026-11-30T08:00:00.000Z\","
            + "\"type\":\"" + PROPERTY + "\",\"datasetId\":\"@none\",\"value\":7}]}]", entities);
    }
}
