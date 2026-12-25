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
import java.util.List;
import java.util.Map;

import org.apache.flink.types.Row;
import org.apache.flink.types.RowKind;
import org.junit.jupiter.api.Test;

/**
 * The ngsild_updates statement of sql_statements.sql against the unitCode sub-attribute row (shacl2flink/unit-codes).
 * The write-back carries only top-level rows, so an unsynced unitCode sub-attribute row never reaches the broker as a
 * sub-property named unitCode; the attribute's unitCode member stays as the model gave it.
 */
public class NgsildUpdatesUnitCodeTest {

    private static final String PROPERTY = "https://uri.etsi.org/ngsi-ld/Property";
    private static final String UNIT_CODE = "https://uri.etsi.org/ngsi-ld/unitCode";
    private static final String ATTR = "https://example.com/hasMotorTemperature";
    private static final LocalDateTime T = LocalDateTime.of(2026, 12, 1, 8, 0, 0, 0);

    private static long offset;

    /** A record with the columns of attributes_source in their order; synced is left unset (unsynced). */
    private static Row row(final String id, final String parentId, final String entityId, final String name,
            final String value, final LocalDateTime at) {
        return Row.ofKind(RowKind.INSERT, id, parentId, entityId, name, "@value", null, PROPERTY, value, "@none",
            null, null, null, null, at, at, offset++);
    }

    private static Row unitRow(final String entityId, final String code) {
        String parent = entityId + "\\" + ATTR;
        return row(parent + "\\" + UNIT_CODE, parent, entityId, UNIT_CODE, code, T);
    }

    /** A record of a later millisecond, which closes the windows before it. */
    private static Row flush() {
        LocalDateTime later = T.plusNanos(50_000_000);
        return row("urn:flush\\p", null, "urn:flush", "https://example.com/p", "1", later);
    }

    @Test
    public void anUnsyncedUnitRowAloneProducesNoUpdate() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(unitRow("urn:unit-only", "KEL"));
        records.add(flush());
        Map<String, String> out = NgsildUpdatesNullValueTest.updates(records);
        assertFalse(out.containsKey("urn:unit-only"), out.toString());
        assertTrue(out.containsKey("urn:flush"), "the statement ran: " + out);
    }

    @Test
    public void anUnsyncedUnitRowBesideItsAttributeAddsNothingToTheUpdate() throws Exception {
        List<Row> records = new ArrayList<>();
        records.add(row("urn:pump\\" + ATTR, null, "urn:pump", ATTR, "300", T));
        records.add(unitRow("urn:pump", "CEL"));
        records.add(flush());
        String entities = NgsildUpdatesNullValueTest.updates(records).get("urn:pump");
        assertEquals("[{\"id\":\"urn:pump\",\"" + ATTR + "\":[{\"observedAt\":\"2026-12-01T08:00:00.000Z\","
            + "\"type\":\"" + PROPERTY + "\",\"datasetId\":\"@none\",\"value\":300}]}]", entities);
        assertFalse(entities.contains("unitCode"), entities);
        assertFalse(entities.contains("CEL"), entities);
    }
}
