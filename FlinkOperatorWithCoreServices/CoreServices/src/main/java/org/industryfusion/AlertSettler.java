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

import java.util.HashSet;
import java.util.Objects;
import java.util.Set;

import org.apache.flink.api.common.functions.OpenContext;
import org.apache.flink.api.common.state.ValueState;
import org.apache.flink.api.common.state.ValueStateDescriptor;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.util.Collector;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Forwards an alert once it has settled (openspec contracts/alert-forwarding):
 * when no record of it came for the quiet time, and at the latest the maximum
 * wait after the first record that waits. The newest state goes out, and only
 * when its severity or text differs from the one forwarded last.
 *
 * The validation can withdraw a verdict and set it again without a change of
 * the data, when a mini-batch ends between the two (#1234). Forwarded, such a
 * pair closes a correct alert in Alerta for a moment, or raises a false one.
 *
 * The time is the clock of this operator, not the records': an alert needs no
 * later record and no heartbeat to go out. Only whether a backlog is being
 * read is judged by the records' time: then a state just read may be an old
 * one whose successor is still to be read, so it waits on, up to the maximum.
 */
public class AlertSettler extends KeyedProcessFunction<String, KeyValueRecord, KeyValueRecord> {
    /** Environment variables of the two limits, in milliseconds. */
    public static final String QUIET_VARIABLE = "ALERT_QUIET_MILLISECONDS";
    public static final String MAXIMUM_VARIABLE = "ALERT_MAXIMUM_WAIT_MILLISECONDS";
    public static final long DEFAULT_QUIET = 500;
    public static final long DEFAULT_MAXIMUM = 10_000;
    /** How far before its start Core Services reads, in milliseconds: an outage up to this long loses no alert. */
    public static final String LOOKBACK_VARIABLE = "ALERT_LOOK_BACK_MILLISECONDS";
    public static final long DEFAULT_LOOK_BACK = 600_000;

    private static final Logger LOG = LoggerFactory.getLogger(AlertSettler.class);
    private static final long serialVersionUID = 1L;

    private final long quiet;
    private final long maximum;

    private transient ValueState<KeyValueRecord> waiting;
    private transient ValueState<Long> quietEnd;
    private transient ValueState<Long> maximumEnd;
    private transient ValueState<String> lastSeverity;
    private transient ValueState<String> lastText;
    /** When this operator read its last record of any alert, and how old that record was then. */
    private transient long lastRead;
    private transient long lastAge;
    /** The look-back of this start: records from before it, the alerts they were of, and how many of those went out. */
    private transient long started;
    private transient Set<String> readAgain;
    private transient Set<String> forwardedAgain;

    /**
     * @param quiet how long an alert has to be quiet, in milliseconds
     * @param maximum how long it waits at most, in milliseconds
     * @throws IllegalArgumentException when the two cannot work together
     */
    public AlertSettler(final long quiet, final long maximum) {
        super();
        if (quiet <= 0 || maximum < quiet) {
            throw new IllegalArgumentException(QUIET_VARIABLE + " must be positive and " + MAXIMUM_VARIABLE
                    + " not shorter than it, got: " + quiet + " and " + maximum);
        }
        this.quiet = quiet;
        this.maximum = maximum;
    }

    /**
     * @param name the environment variable, for the message
     * @param value its value, null when it is not set
     * @param unset what holds when it is not set
     * @return the limit in milliseconds
     */
    public static long parse(final String name, final String value, final long unset) {
        long limit = unset;
        if (value != null) {
            try {
                limit = Long.parseLong(value.trim());
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException(name + " must be a number of milliseconds, got: " + value, e);
            }
        }
        return limit;
    }

    /**
     * @param value the look-back of the environment, null when it is not set
     * @param maximum the maximum wait; what waited at the restart has to be read again
     * @return the look-back in milliseconds
     */
    public static long lookBack(final String value, final long maximum) {
        final long lookBack = parse(LOOKBACK_VARIABLE, value, DEFAULT_LOOK_BACK);
        if (lookBack <= maximum) {
            throw new IllegalArgumentException(LOOKBACK_VARIABLE + " must be longer than " + MAXIMUM_VARIABLE
                    + ", got: " + lookBack + " and " + maximum);
        }
        return lookBack;
    }

    /** What the look-back did so far, for the log: {alerts read again, of them forwarded}. */
    public long[] lookBackCounts() {
        return readAgain == null ? new long[] {0, 0} : new long[] {readAgain.size(), forwardedAgain.size()};
    }

    @Override
    public void open(final OpenContext context) {
        waiting = getRuntimeContext().getState(new ValueStateDescriptor<>("waiting", KeyValueRecord.class));
        quietEnd = getRuntimeContext().getState(new ValueStateDescriptor<>("quietEnd", Long.class));
        maximumEnd = getRuntimeContext().getState(new ValueStateDescriptor<>("maximumEnd", Long.class));
        lastSeverity = getRuntimeContext().getState(new ValueStateDescriptor<>("lastSeverity", String.class));
        lastText = getRuntimeContext().getState(new ValueStateDescriptor<>("lastText", String.class));
        started = 0;
        readAgain = new HashSet<>();
        forwardedAgain = new HashSet<>();
    }

    @Override
    public void processElement(final KeyValueRecord record, final Context context, final Collector<KeyValueRecord> collector)
            throws Exception {
        final long now = context.timerService().currentProcessingTime();
        if (started == 0) {
            started = now;
            // every alert read again has gone out, or not, by then
            context.timerService().registerProcessingTimeTimer(now + 2 * maximum);
        }
        if (readAgain != null && context.timestamp() != null && context.timestamp() < started) {
            readAgain.add(record.getStringKey());
        }
        lastRead = now;
        lastAge = context.timestamp() == null ? 0 : now - context.timestamp();
        if (maximumEnd.value() == null) {
            maximumEnd.update(now + maximum);
            context.timerService().registerProcessingTimeTimer(now + maximum);
        }
        waiting.update(record);
        waitUntil(now + quiet, context);
    }

    @Override
    public void onTimer(final long time, final OnTimerContext context, final Collector<KeyValueRecord> collector)
            throws Exception {
        if (readAgain != null && time >= started + 2 * maximum) {
            if (LOG.isInfoEnabled()) {
                LOG.info("Look-back after the start: {} alerts read again, {} of them forwarded", readAgain.size(), forwardedAgain.size());
            }
            readAgain = null;
            forwardedAgain = null;
        }
        final Long end = maximumEnd.value();
        if (end != null && time >= end) {
            forward(context, collector);
        } else if (quietEnd.value() != null && time >= quietEnd.value()) {
            if (isBehind(time)) {
                waitUntil(time + quiet, context);
            } else {
                forward(context, collector);
            }
        }
    }

    /** The records just read are old: more of them are to come. */
    private boolean isBehind(final long now) {
        return now - lastRead < quiet && lastAge > quiet;
    }

    private void waitUntil(final long end, final Context context) throws Exception {
        if (quietEnd.value() != null) {
            context.timerService().deleteProcessingTimeTimer(quietEnd.value());
        }
        // the maximum's timer stands for both when they fall together
        if (end < maximumEnd.value()) {
            quietEnd.update(end);
            context.timerService().registerProcessingTimeTimer(end);
        } else {
            quietEnd.clear();
        }
    }

    private void forward(final OnTimerContext context, final Collector<KeyValueRecord> collector) throws Exception {
        final KeyValueRecord newest = waiting.value();
        if (quietEnd.value() != null) {
            context.timerService().deleteProcessingTimeTimer(quietEnd.value());
        }
        context.timerService().deleteProcessingTimeTimer(maximumEnd.value());
        waiting.clear();
        quietEnd.clear();
        maximumEnd.clear();
        final String severity = newest.getValue().getSeverity();
        final String text = newest.getValue().getText();
        if (!Objects.equals(severity, lastSeverity.value()) || !Objects.equals(text, lastText.value())) {
            lastSeverity.update(severity);
            lastText.update(text);
            collector.collect(newest);
            if (readAgain != null && readAgain.contains(newest.getStringKey())) {
                forwardedAgain.add(newest.getStringKey());
            }
        }
    }
}
