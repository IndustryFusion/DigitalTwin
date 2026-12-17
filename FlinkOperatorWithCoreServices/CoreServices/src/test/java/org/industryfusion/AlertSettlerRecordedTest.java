/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

package org.industryfusion;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.api.java.functions.KeySelector;
import org.apache.flink.streaming.api.operators.KeyedProcessOperator;
import org.apache.flink.streaming.util.KeyedOneInputStreamOperatorTestHarness;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.Test;

/**
 * What the validation really wrote while the same values were sent again and
 * again (#1234), replayed with its times: alerts that close and reopen, and
 * alerts that are raised for a moment. Nothing about the machines changed.
 */
public class AlertSettlerRecordedTest {
    /** The quiet time that fits the batches of 250 ms the topic was recorded with. */
    private static final long RECORDED_QUIET = 1000;

    /** When the last machine had settled after the start of the recording. */
    private static final long SETTLED = 20_000;

    /** How often each alert changed between raised and ok, as forwarded after SETTLED; and its last state. */
    private static Map<String, List<String>> replay(final long quiet, final long maximum) throws Exception {
        final Map<String, List<String>> states = new HashMap<>();
        try (KeyedOneInputStreamOperatorTestHarness<String, KeyValueRecord, KeyValueRecord> harness =
                new KeyedOneInputStreamOperatorTestHarness<>(new KeyedProcessOperator<>(new AlertSettler(quiet, maximum)),
                        (KeySelector<KeyValueRecord, String>) KeyValueRecord::getStringKey, Types.STRING);
                BufferedReader lines = new BufferedReader(new InputStreamReader(
                        AlertSettlerRecordedTest.class.getResourceAsStream("/alerts-bulk-recorded.tsv"), StandardCharsets.UTF_8))) {
            harness.open();
            final KeyValueRecordDeserializer deserializer = new KeyValueRecordDeserializer();
            final long start = 1_000_000;
            long now = 0;
            for (String line = lines.readLine(); line != null; line = lines.readLine()) {
                if (line.startsWith("#")) {
                    continue;
                }
                final String[] parts = line.split("\t", 3);
                // the clock goes on in steps, as timers fire between two records
                final long next = Long.parseLong(parts[0]);
                advance(harness, start, now, next, states);
                now = next;
                final List<KeyValueRecord> read = new ArrayList<>();
                deserializer.deserialize(new ConsumerRecord<>("iff.alerts.bulk", 0, 0L,
                        parts[1].getBytes(StandardCharsets.UTF_8),
                        "null".equals(parts[2]) ? null : parts[2].getBytes(StandardCharsets.UTF_8)), new ListCollector(read));
                harness.processElement(read.get(0), start + now);
            }
            advance(harness, start, now, now + 2 * maximum, states);
        }
        return states;
    }

    private static void advance(final KeyedOneInputStreamOperatorTestHarness<String, KeyValueRecord, KeyValueRecord> harness,
            final long start, final long from, final long to, final Map<String, List<String>> states) throws Exception {
        for (long time = from; time <= to; time += 50) {
            harness.setProcessingTime(start + time);
            for (final KeyValueRecord record : harness.extractOutputValues()) {
                final List<String> known = states.computeIfAbsent(record.getStringKey(), key -> new ArrayList<>());
                final String state = record.getValue().getSeverity();
                if (known.isEmpty() || !known.get(known.size() - 1).endsWith(state)) {
                    // the first record of an alert goes out as ok too: after a restart it may be open in Alerta
                    final boolean firstOk = known.isEmpty() && "ok".equals(state);
                    known.add((time > SETTLED && !firstOk ? "late " : "") + state);
                }
            }
            harness.getOutput().clear();
        }
        harness.setProcessingTime(start + to);
    }

    private static long late(final Map<String, List<String>> states) {
        return states.values().stream().flatMap(List::stream).filter(state -> state.startsWith("late ")).count();
    }

    @Test
    public void nothingFalseGoesOutWithTheDefaults() throws Exception {
        final Map<String, List<String>> states = replay(RECORDED_QUIET, AlertSettler.DEFAULT_MAXIMUM);
        assertEquals("no alert changed its state after the machines had settled: " + states, 0, late(states));
        assertTrue("the real alerts went out", states.values().stream()
                .filter(known -> known.get(known.size() - 1).endsWith("warning")).count() > 20);
    }

    @Test
    public void withTheFormerWaitTheSameRecordsCloseAndReopenAlerts() throws Exception {
        assertTrue(late(replay(200, AlertSettler.DEFAULT_MAXIMUM)) > 50);
    }

    @Test
    public void theLastStateIsTheSameWhateverTheWait() throws Exception {
        final Map<String, List<String>> defaults = replay(RECORDED_QUIET, AlertSettler.DEFAULT_MAXIMUM);
        for (final Map.Entry<String, List<String>> alert : replay(200, AlertSettler.DEFAULT_MAXIMUM).entrySet()) {
            final String last = alert.getValue().get(alert.getValue().size() - 1).replace("late ", "");
            // an alert that was only ever raised falsely never goes out with the defaults, and is ok here
            final List<String> known = defaults.get(alert.getKey());
            assertEquals(alert.getKey(), last, known == null ? "ok" : known.get(known.size() - 1).replace("late ", ""));
        }
    }

    private static final class ListCollector implements org.apache.flink.util.Collector<KeyValueRecord> {
        private final List<KeyValueRecord> list;

        ListCollector(final List<KeyValueRecord> list) {
            this.list = list;
        }

        @Override
        public void collect(final KeyValueRecord record) {
            list.add(record);
        }

        @Override
        public void close() {
            // nothing to close
        }
    }
}
