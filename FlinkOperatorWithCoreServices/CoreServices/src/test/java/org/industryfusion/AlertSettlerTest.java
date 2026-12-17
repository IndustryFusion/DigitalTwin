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
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

import org.apache.flink.api.common.typeinfo.Types;
import org.apache.flink.api.java.functions.KeySelector;
import org.apache.flink.streaming.api.operators.KeyedProcessOperator;
import org.apache.flink.streaming.util.KeyedOneInputStreamOperatorTestHarness;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;

/**
 * openspec contracts/alert-forwarding: an alert is forwarded once it has
 * settled. The harness holds the clock: nothing here waits.
 */
public class AlertSettlerTest {
    private static final long QUIET = 2000;
    private static final long MAXIMUM = 10000;
    private static final String WARNING = "warning";
    private static final String OK = "ok";

    private KeyedOneInputStreamOperatorTestHarness<String, KeyValueRecord, KeyValueRecord> harness;
    private AlertSettler settler;
    private long now;

    @Before
    public void open() throws Exception {
        settler = new AlertSettler(QUIET, MAXIMUM);
        harness = new KeyedOneInputStreamOperatorTestHarness<>(
                new KeyedProcessOperator<>(settler),
                (KeySelector<KeyValueRecord, String>) KeyValueRecord::getStringKey, Types.STRING);
        harness.open();
        now = 1_000_000;
        harness.setProcessingTime(now);
    }

    @After
    public void close() throws Exception {
        harness.close();
    }

    private void pass(final long millis) throws Exception {
        now += millis;
        harness.setProcessingTime(now);
    }

    /** A record written `age` ms ago is read now. */
    private void read(final String alert, final String severity, final String text, final long age) throws Exception {
        final AlertValueObject value = new AlertValueObject(alert, "Event", "Development");
        value.setSeverity(severity);
        value.setText(text);
        harness.processElement(new KeyValueRecord(new AlertKeyObject(alert, "Event", "Development"), value, alert), now - age);
    }

    private void write(final String alert, final String severity, final String text) throws Exception {
        read(alert, severity, text, 0);
    }

    /** What went out since the last call, as "alert severity text". */
    private List<String> forwarded() {
        final List<String> out = new ArrayList<>();
        for (final KeyValueRecord record : harness.extractOutputValues()) {
            out.add(record.getStringKey() + " " + record.getValue().getSeverity() + " " + record.getValue().getText());
        }
        harness.getOutput().clear();
        return out;
    }

    private static List<String> sorted(final List<String> list) {
        Collections.sort(list);
        return list;
    }

    private void settled(final String alert, final String severity, final String text) throws Exception {
        write(alert, severity, text);
        pass(QUIET);
        assertEquals(Collections.singletonList(alert + " " + severity + " " + text), forwarded());
    }

    @Test
    public void aRealChangeGoesOutOnceAfterTheQuietTimeWithoutAnotherRecord() throws Exception {
        write("a", WARNING, "hot");
        pass(QUIET - 1);
        assertTrue("it still waits", forwarded().isEmpty());
        pass(1);
        assertEquals(Collections.singletonList("a warning hot"), forwarded());
        pass(10 * MAXIMUM);
        assertTrue("once", forwarded().isEmpty());
    }

    @Test
    public void aVerdictWithdrawnAndSetAgainIsNotForwarded() throws Exception {
        settled("a", WARNING, "hot");
        write("a", OK, "Ok");
        pass(QUIET - 1);
        write("a", WARNING, "hot");
        pass(10 * MAXIMUM);
        assertTrue(forwarded().isEmpty());
    }

    @Test
    public void aFalseRaiseIsNotForwarded() throws Exception {
        settled("a", OK, "Ok");
        write("a", WARNING, "Found 0 properties");
        pass(1700);
        write("a", OK, "Ok");
        pass(10 * MAXIMUM);
        assertTrue(forwarded().isEmpty());
    }

    @Test
    public void anAlertThatNeverBecomesQuietGoesOutAtTheMaximumWithItsNewestText() throws Exception {
        final List<String> out = new ArrayList<>();
        for (int second = 0; second < 60; second++) {
            write("a", WARNING, "value " + second);
            pass(1000);
            out.addAll(forwarded());
        }
        // the wait starts with the first record that waits: 0, 10, 20, ...
        assertEquals(Arrays.asList("a warning value 9", "a warning value 19", "a warning value 29",
                "a warning value 39", "a warning value 49", "a warning value 59"), out);
    }

    @Test
    public void changesFurtherApartThanTheQuietTimeEachGoOutOnce() throws Exception {
        final List<String> out = new ArrayList<>();
        for (final String state : Arrays.asList("ok Ok", "warning hot", "warning hot", "warning hotter", "ok Ok")) {
            final String[] parts = state.split(" ");
            write("a", parts[0], parts[1]);
            pass(QUIET + 1);
            out.addAll(forwarded());
        }
        assertEquals(Arrays.asList("a ok Ok", "a warning hot", "a warning hotter", "a ok Ok"), out);
    }

    @Test
    public void aPairFurtherApartThanTheQuietTimeIsForwarded() throws Exception {
        settled("a", WARNING, "hot");
        settled("a", OK, "Ok");
        settled("a", WARNING, "hot");
    }

    @Test
    public void alertsDoNotWaitForEachOther() throws Exception {
        write("a", WARNING, "hot");
        pass(1500);
        write("b", WARNING, "cold");
        pass(500);
        assertEquals(Collections.singletonList("a warning hot"), forwarded());
        pass(1500);
        assertEquals(Collections.singletonList("b warning cold"), forwarded());
    }

    @Test
    public void theMaximumOfOneWaitDoesNotEndTheNext() throws Exception {
        settled("a", WARNING, "hot");
        pass(MAXIMUM - QUIET - 500);
        write("a", OK, "Ok");
        pass(1000);
        assertTrue("the first wait's maximum passed, this one waits since 1 s", forwarded().isEmpty());
        pass(1000);
        assertEquals(Collections.singletonList("a ok Ok"), forwarded());
    }

    @Test
    public void whileABacklogIsReadAnOldStateWaits() throws Exception {
        // the newest state of `a` is 5 s of reading away from its first one; other alerts are read in between
        read("a", WARNING, "old", 60_000);
        for (int i = 0; i < 50; i++) {
            pass(100);
            read("other" + i, OK, "Ok", 60_000 - i * 1000);
        }
        read("a", OK, "Ok", 5_000);
        assertTrue("no state of a backlog goes out while it is read", forwarded().isEmpty());
        pass(QUIET);
        final List<String> out = forwarded();
        assertTrue(out.contains("a ok Ok"));
        assertTrue(out.toString(), !out.contains("a warning old"));
    }

    @Test
    public void aBacklogNeverHoldsAnAlertLongerThanTheMaximum() throws Exception {
        read("a", WARNING, "old", 600_000);
        for (int i = 0; i < 99; i++) {
            pass(100);
            read("other", OK, "Ok " + i, 600_000);
        }
        assertTrue(!forwarded().contains("a warning old"));
        pass(100);
        assertTrue(forwarded().contains("a warning old"));
    }

    @Test
    public void theLookBackCountsWhatWasReadAgainAndWhatWentOut() throws Exception {
        read("a", WARNING, "hot", 50_000);
        read("a", OK, "Ok", 40_000);
        read("b", WARNING, "cold", 1_000);
        pass(MAXIMUM);
        read("c", WARNING, "new", 0);
        pass(QUIET);
        assertEquals(Arrays.asList("a ok Ok", "b warning cold", "c warning new"), sorted(forwarded()));
        assertEquals("c came after the start", "[2, 2]", Arrays.toString(settler.lookBackCounts()));
        pass(2 * MAXIMUM);
        assertEquals("logged and forgotten", "[0, 0]", Arrays.toString(settler.lookBackCounts()));
        write("a", WARNING, "hot");
        pass(QUIET);
        assertEquals(Collections.singletonList("a warning hot"), forwarded());
    }

    @Test
    public void theLimits() {
        assertEquals(2000, AlertSettler.parse("QUIET", null, 2000));
        assertEquals(500, AlertSettler.parse("QUIET", " 500 ", 2000));
        assertThrows(IllegalArgumentException.class, () -> AlertSettler.parse("QUIET", "2 s", 2000));
        assertThrows(IllegalArgumentException.class, () -> new AlertSettler(0, 10));
        final IllegalArgumentException both = assertThrows(IllegalArgumentException.class, () -> new AlertSettler(2000, 1000));
        assertTrue(both.getMessage(), both.getMessage().contains("2000") && both.getMessage().contains("1000"));
        assertEquals(600_000, AlertSettler.lookBack(null, 10_000));
        assertEquals(60_000, AlertSettler.lookBack("60000", 10_000));
        final IllegalArgumentException tooShort = assertThrows(IllegalArgumentException.class,
                () -> AlertSettler.lookBack("10000", 10_000));
        assertTrue(tooShort.getMessage(), tooShort.getMessage().contains(AlertSettler.LOOKBACK_VARIABLE));
    }
}
